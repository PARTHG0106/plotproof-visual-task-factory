"""Stage an allowlisted, scanned public source tree without publishing or Git writes.

The destination must not exist. Historical data and judge release assets are
deliberately separate. No credential values appear in reports or errors.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import posixpath
import re
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
TOP_LEVEL = (
    ".dockerignore", ".env.example", ".gitignore", "Dockerfile", "compose.yaml",
    "README.md", "pyproject.toml", "requirements.txt", "requirements-dev.txt",
    "requirements-gpu.txt", "PROJECT_DECISION.md", "IMPLEMENTATION_CONTRACT.md",
    "KAGGLE_COMPUTE.md", "docs/index.html",
)
SCOPES = {
    "plotproof": {".py"}, "scripts": {".py"}, "tests": {".py"},
    "docs": {".md"}, "docs/assets": {".jpg", ".jpeg", ".png", ".svg"},
    "notebooks/templates": {".py"}, "web/src": {".ts", ".tsx", ".css"},
    "web/tests": {".mjs"}, "web/public": {".svg", ".png", ".ico"},
}
WEB_FILES = (".gitignore", "index.html", "package.json", "package-lock.json", "tsconfig.json", "vite.config.ts")
SECRET_PATTERNS = {
    "private_key": re.compile(rb"(?m)^-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    "github_token": re.compile(rb"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b"),
    "aws_access_key": re.compile(rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "slack_token": re.compile(rb"\bxox[baprs]-[A-Za-z0-9-]{20,}\b"),
    "google_api_key": re.compile(rb"\bAIza[0-9A-Za-z_-]{35}\b"),
    "openai_key": re.compile(rb"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{40,}\b"),
}
NOTICES = """# Third-party notices

PlotProof's chart renderer calls `PIL.ImageFont.load_default`. Its embedded
Aileron font is distributed by the separately installed Pillow package under
Pillow's included license notices. No separate font binary is copied into this
source repository.

The web build installs `@fontsource/dm-sans` and `@fontsource/instrument-serif`
from npm. Their font files and license notices remain with those dependency
packages. Other dependencies retain their own licenses and notices.

No project-wide license has been selected in this source snapshot. These
third-party notices do not grant a license to PlotProof itself.
"""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def confined_read(root: Path, relative: str) -> bytes:
    target = root
    for part in relative.split("/"):
        target /= part
        if target.is_symlink() or (hasattr(target, "is_junction") and target.is_junction()):
            raise ValueError("Linked publication source is forbidden")
    if not target.resolve().is_relative_to(root) or not target.is_file():
        raise ValueError(f"Missing allowlisted publication file: {relative}")
    return target.read_bytes()


def known_secrets(root: Path) -> list[bytes]:
    """Read only named credential fields and keep their values in memory."""
    values = []
    profile = Path(os.environ.get("PLOTPROOF_KAGGLE_PROFILE", str(root / "kaggle-nilesh.json")))
    if profile.is_file():
        key = json.loads(profile.read_text(encoding="utf-8-sig")).get("key")
        if isinstance(key, str) and len(key) >= 8:
            values.append(key.encode())
    for name in ("KAGGLE_KEY", "KAGGLE_API_TOKEN", "GH_TOKEN", "GITHUB_TOKEN", "PLOTPROOF_API_KEY", "PLOTPROOF_ACCESS_PASSWORD"):
        value = os.environ.get(name)
        if value and len(value) >= 8:
            values.append(value.encode())
    return list(set(values))


def collect(root: Path) -> dict[str, bytes]:
    selected = set(TOP_LEVEL)
    selected.update("web/" + name for name in WEB_FILES)
    for folder, suffixes in SCOPES.items():
        directory = root / folder
        if not directory.is_dir():
            raise ValueError(f"Missing publication source directory: {folder}")
        selected.update(path.relative_to(root).as_posix() for path in directory.iterdir()
                        if path.is_file() and path.suffix.lower() in suffixes)
    content = {name: confined_read(root, name) for name in sorted(selected)}
    content["THIRD_PARTY_NOTICES.md"] = NOTICES.encode()
    return content


def scan(files: dict[str, bytes], secrets: list[bytes]) -> tuple[list[dict], list[dict]]:
    findings, links = [], []
    for name, data in files.items():
        for label, pattern in SECRET_PATTERNS.items():
            if pattern.search(data):
                findings.append({"path": name, "kind": label})
        if any(secret in data for secret in secrets):
            findings.append({"path": name, "kind": "exact_known_secret_match"})
        if name.endswith(".md"):
            text = data.decode("utf-8-sig")
            for raw in re.findall(r"!?\[[^\]]*\]\(([^)]+)\)", text):
                href = raw.strip().split(' "', 1)[0].strip("<>")
                parsed = urlsplit(href)
                if parsed.scheme or parsed.netloc or not parsed.path:
                    continue
                relative = posixpath.normpath((Path(name).parent / unquote(parsed.path)).as_posix())
                if relative not in files:
                    links.append({"source": name, "target": href})
    return findings, links


def build(output: Path, receipt_path: Path, *, root: Path = ROOT) -> dict:
    root = root.resolve()
    output, receipt_path = output.absolute(), receipt_path.absolute()
    if output.exists() or receipt_path.exists():
        raise FileExistsError("Publication staging and receipt destinations must be new")
    for target in (output, receipt_path):
        current = target
        while current != current.parent:
            if current.is_symlink() or (hasattr(current, "is_junction") and current.is_junction()):
                raise ValueError("Linked publication destinations are forbidden")
            current = current.parent
    files = collect(root)
    secrets = known_secrets(root)
    findings, missing_links = scan(files, secrets)
    if findings:
        # Names and classifications only: never print a matched credential.
        raise ValueError("Secret scan rejected files: " + json.dumps(findings))
    output.mkdir(parents=True)
    for name, data in files.items():
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    staged = {path.relative_to(output).as_posix(): path.read_bytes() for path in output.rglob("*") if path.is_file()}
    if files != staged:
        raise ValueError("Staged source inventory or bytes differ from the scanned snapshot")
    receipt = {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "accepted": not missing_links,
        "staging_directory": str(output),
        "file_count": len(files), "total_bytes": sum(map(len, files.values())),
        "inventory": {name: {"bytes": len(data), "sha256": sha256(data)} for name, data in sorted(files.items())},
        "secret_scan": {"pattern_classes": sorted(SECRET_PATTERNS), "known_credentials_compared": len(secrets),
                        "findings": findings, "matched_values_logged": False},
        "missing_local_markdown_links": missing_links,
        "excluded": [".git", ".local", ".env and credentials", "data", "remote-output", "node_modules", "web/dist",
                     "generated notebooks", "sources/ organizer materials", "output/ audit logs and release assets"],
        "run_instructions": "README includes Docker and Python/Node setup, generation, verification and Kaggle commands. Retained evidence is a separate release asset; no data is fabricated.",
        "third_party_assets": "Pillow supplies its embedded Aileron at install time; frontend font packages retain their own licenses. THIRD_PARTY_NOTICES.md included. No project license invented.",
        "remote_actions": "None: no Git initialization, commit, repository creation, push, upload or publication.",
    }
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return {key: value for key, value in receipt.items() if key != "inventory"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(build(args.output, args.receipt), indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps({"accepted": False, "error": str(error)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
