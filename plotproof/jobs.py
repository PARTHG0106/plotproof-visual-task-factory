"""Bounded local API jobs and conservative recovery of interrupted API work.

This is deliberately not a durable task broker. A dead server's jobs are failed,
never retried automatically, because hosted model requests can incur charges.
"""
from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
import errno
import json
import os
from pathlib import Path
import socket
import threading
import uuid

from .storage import artifact_dir, confined_path, data_root, read_json, utc_now, write_json


class JobCapacityError(RuntimeError):
    """The local executor cannot accept another job."""


class JobReservation:
    def __init__(self, executor: "BoundedJobExecutor"):
        self.executor = executor
        self._released = False
        self._submitted = False
        self._lock = threading.Lock()

    def release(self) -> None:
        with self._lock:
            if not self._released:
                self._released = True
                self.executor._slots.release()


class BoundedJobExecutor:
    """Reserve capacity before persisting a pending job, then submit it once."""

    def __init__(self, max_workers: int = 2, max_pending: int = 6):
        if max_workers < 1 or max_pending < 0:
            raise ValueError("Job worker count must be positive and pending capacity nonnegative")
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="plotproof-evaluate")
        self._slots = threading.BoundedSemaphore(max_workers + max_pending)
        self._state_lock = threading.Lock()
        self.closed = False

    def reserve(self) -> JobReservation:
        with self._state_lock:
            if self.closed or not self._slots.acquire(blocking=False):
                raise JobCapacityError("Evaluation capacity is full or the server is shutting down")
            return JobReservation(self)

    def submit_reserved(self, reservation: JobReservation, function, *args, on_cancel=None) -> Future:
        if reservation.executor is not self:
            raise ValueError("Job reservation belongs to another executor")
        with reservation._lock:
            if reservation._released or reservation._submitted:
                raise ValueError("Job reservation is no longer available")
            reservation._submitted = True
        try:
            future = self._executor.submit(function, *args)
        except BaseException:
            reservation.release()
            raise

        def completed(result):
            try:
                if result.cancelled() and on_cancel is not None:
                    on_cancel()
            finally:
                reservation.release()

        future.add_done_callback(completed)
        return future

    def shutdown(self, *, wait: bool = False) -> None:
        with self._state_lock:
            self.closed = True
        self._executor.shutdown(wait=wait, cancel_futures=True)


def _process_info(pid: int) -> tuple[str, str | None]:
    """Return alive/dead/unknown and a PID-reuse-resistant creation token."""
    if os.name == "nt":
        # os.kill(pid, 0) is not a portable liveness probe on Windows.
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ("dead" if ctypes.get_last_error() == 87 else "unknown"), None
        try:
            exit_code = wintypes.DWORD()
            if not kernel.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return "unknown", None
            if exit_code.value != 259:  # STILL_ACTIVE
                return "dead", None
            created, exited, system, user = (wintypes.FILETIME() for _ in range(4))
            if kernel.GetProcessTimes(handle, *(ctypes.byref(value) for value in (created, exited, system, user))):
                token = (created.dwHighDateTime << 32) | created.dwLowDateTime
                return "alive", f"windows:{token}"
            return "alive", None
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return "dead", None
    except OSError as error:
        return ("dead" if error.errno == errno.ESRCH else "unknown"), None
    try:
        # The comm field may contain spaces or parentheses; fields after its final
        # closing parenthesis start with field 3. Start time is field 22.
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        return "alive", f"linux:{boot}:{fields[19]}"
    except (OSError, IndexError):
        return "alive", None


def _job_host() -> str:
    # An operator can keep this namespace stable across recreation of the same
    # local container. It must identify one execution host/PID namespace only.
    return os.environ.get("PLOTPROOF_JOB_HOST", "").strip() or socket.gethostname()


def api_job_identity() -> dict:
    return {"version": 1, "session_id": uuid.uuid4().hex,
            "owner": {"host": _job_host(), "pid": os.getpid(),
                      "process_start": _process_info(os.getpid())[1]}}


def owner_state(owner: dict) -> str:
    if (not isinstance(owner, dict) or not isinstance(owner.get("host"), str)
            or type(owner.get("pid")) is not int or owner["pid"] <= 0):
        return "unknown"
    if owner["host"].casefold() != _job_host().casefold():
        return "foreign"
    state, token = _process_info(owner["pid"])
    if state == "alive" and token and owner.get("process_start") and token != owner["process_start"]:
        return "dead"  # The PID was reused; the recorded owner has exited.
    return state


def mark_api_job_failed(directory: Path, identity: dict, reason: str) -> bool:
    metadata_path = confined_path(directory, "run.json")
    metadata = read_json(metadata_path)
    if (not isinstance(metadata, dict) or metadata.get("api_job") != identity
            or metadata.get("status") not in {"pending", "running"}):
        return False
    metadata.update(status="failed", completed_at=utc_now(), error=reason, interrupted=True)
    write_json(metadata_path, metadata)
    write_json(confined_path(directory, "error.json"), {"error": reason, "created_at": utc_now()})
    return True


def recover_api_jobs() -> list[str]:
    """Fail only locally owned dead API jobs; retain responses and foreign/CLI locks."""
    parent = confined_path(data_root(), "runs")
    if not parent.exists():
        return []
    recovered = []
    for child in parent.iterdir():
        if child.name.startswith(".") or not child.is_dir():
            continue
        recovery_bytes = None
        lock = None
        try:
            directory = artifact_dir("runs", child.name)
            metadata = read_json(confined_path(directory, "run.json"))
            identity = metadata.get("api_job") if isinstance(metadata, dict) else None
            if (metadata.get("status") not in {"pending", "running"} or not isinstance(identity, dict)
                    or identity.get("version") != 1 or not identity.get("session_id")
                    or owner_state(identity.get("owner")) != "dead"):
                continue
            lock = confined_path(directory, ".evaluation.lock")
            if lock.exists():
                original = lock.read_bytes()
                locked = json.loads(original)
                if (not isinstance(locked, dict) or locked.get("api_job") != identity
                        or locked.get("pid") != identity["owner"]["pid"]):
                    continue  # CLI, foreign, malformed or different-owner lock.
                if lock.read_bytes() != original:
                    continue
                lock.unlink()
            # Hold the evaluator's own exclusive lock while updating metadata,
            # so a CLI resume cannot start concurrently with reconciliation.
            descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            recovery_bytes = json.dumps({"pid": os.getpid(), "recovery_id": uuid.uuid4().hex}).encode()
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(recovery_bytes)
            reason = ("API evaluation was interrupted: its owning server process exited. "
                      "No requests were retried. Inspect retained responses before an explicit CLI resume.")
            if mark_api_job_failed(directory, identity, reason):
                recovered.append(child.name)
        except (OSError, ValueError, TypeError, AttributeError):
            continue  # Do not take ownership of artifacts we cannot establish.
        finally:
            if lock is not None and recovery_bytes is not None:
                try:
                    if lock.read_bytes() == recovery_bytes:
                        lock.unlink()
                except OSError:
                    pass
    return recovered
