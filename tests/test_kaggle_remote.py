"""Credential-profile regressions using generated credentials and a mocked CLI."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


SPEC = importlib.util.spec_from_file_location(
    "kaggle_remote_under_test", Path(__file__).resolve().parents[1] / "scripts/kaggle_remote.py"
)
remote = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(remote)


class KaggleRemoteProfileTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="plotproof-profile-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.default = {"username": "fixture-default", "key": "FAKE_DEFAULT_KEY_FOR_TESTS"}
        self.selected = {"username": "fixture-alternate", "key": "FAKE_ALTERNATE_KEY_FOR_TESTS"}
        self.default_path = self.root / "kaggle-nilesh.json"
        self.selected_path = self.root / "kaggle-krishna.json"
        self.default_path.write_text(json.dumps(self.default), encoding="utf-8")
        self.selected_path.write_text(json.dumps(self.selected), encoding="utf-8")

    def invoke(self, *, arguments=None, environment=None, executable="fixture-kaggle", effect=None):
        if arguments is None:
            arguments = ["kernels", "status", "fixture-owner/private-smoke"]
        if environment is None:
            environment = {"PLOTPROOF_KAGGLE_PROFILE": str(self.selected_path)}
        stdout, stderr = io.StringIO(), io.StringIO()
        with (mock.patch.object(remote, "PROJECT_ROOT", self.root),
              mock.patch.object(sys, "argv", ["kaggle_remote.py", *arguments]),
              mock.patch.dict(os.environ, environment, clear=True),
              mock.patch.object(remote.shutil, "which", return_value=executable) as which,
              mock.patch.object(remote.subprocess, "run", side_effect=effect) as run,
              contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr)):
            if effect is None:
                run.return_value = subprocess.CompletedProcess([], 0, "", "")
            before = dict(os.environ)
            code = remote.main()
            self.assertEqual(dict(os.environ), before, "The parent environment must remain unchanged")
        return code, stdout.getvalue(), stderr.getvalue(), which, run

    def test_explicit_alternate_profile_overrides_default_and_ambient_authentication(self):
        ambient = self.root / "ambient-config"
        ambient.mkdir()
        sentinel = ambient / "kaggle.json"
        sentinel_bytes = b'{"username":"ambient-fixture","key":"FAKE_AMBIENT_KEY"}'
        sentinel.write_bytes(sentinel_bytes)
        environment = {"PLOTPROOF_KAGGLE_PROFILE": str(self.selected_path),
                       "KAGGLE_USERNAME": "ambient-fixture", "KAGGLE_KEY": "FAKE_AMBIENT_KEY",
                       "KAGGLE_API_TOKEN": "FAKE_AMBIENT_API_TOKEN", "KAGGLE_CONFIG_DIR": str(ambient),
                       "KEEP_THIS_VARIABLE": "untouched"}
        configs = []
        arguments = ["kernels", "output", "fixture-owner/private-smoke", "-p", "folder with spaces/\u03bb"]

        def child(command, **kwargs):
            self.assertEqual(command, ["fixture-kaggle", *arguments])
            child_env = kwargs["env"]
            self.assertEqual(child_env["KAGGLE_USERNAME"], self.selected["username"])
            self.assertEqual(child_env["KAGGLE_KEY"], self.selected["key"])
            self.assertNotIn("KAGGLE_API_TOKEN", child_env)
            self.assertEqual(child_env["KEEP_THIS_VARIABLE"], "untouched")
            self.assertEqual(child_env["PYTHONIOENCODING"], "utf-8")
            self.assertEqual(child_env["PYTHONUTF8"], "1")
            config = Path(child_env["KAGGLE_CONFIG_DIR"])
            self.assertTrue(config.is_dir())
            self.assertNotEqual(config, ambient)
            self.assertEqual(list(config.iterdir()), [])
            configs.append(config)
            self.assertEqual({key: value for key, value in kwargs.items() if key != "env"},
                             {"capture_output": True, "text": True, "encoding": "utf-8",
                              "errors": "replace", "check": False})
            return subprocess.CompletedProcess(command, 0, "complete\n", "")

        code, stdout, stderr, which, run = self.invoke(arguments=arguments, environment=environment, effect=child)
        self.assertEqual((code, stdout, stderr), (0, "complete\n", ""))
        which.assert_called_once_with("kaggle")
        run.assert_called_once()
        self.assertEqual(len(configs), 1)
        self.assertFalse(configs[0].exists())
        self.assertEqual(sentinel.read_bytes(), sentinel_bytes)

    def test_default_profile_is_selected_only_when_no_alternate_is_requested(self):
        def child(command, **kwargs):
            self.assertEqual(kwargs["env"]["KAGGLE_USERNAME"], self.default["username"])
            self.assertEqual(kwargs["env"]["KAGGLE_KEY"], self.default["key"])
            return subprocess.CompletedProcess(command, 0, "", "")

        code, _, _, _, run = self.invoke(environment={}, effect=child)
        self.assertEqual(code, 0)
        run.assert_called_once()

    def test_temporary_config_cleanup_and_key_redaction_on_success_and_nonzero_exit(self):
        configs = []
        for returncode in (0, 17):
            with self.subTest(returncode=returncode):
                key = self.selected["key"]

                def child(command, **kwargs):
                    config = Path(kwargs["env"]["KAGGLE_CONFIG_DIR"])
                    self.assertTrue(config.is_dir())
                    (config / "generated-cli-state.json").write_text("fixture state", encoding="utf-8")
                    configs.append(config)
                    return subprocess.CompletedProcess(command, returncode, f"out {key} {key}\n", f"err {key} {key}\n")

                code, stdout, stderr, _, run = self.invoke(effect=child)
                self.assertEqual(code, returncode)
                self.assertEqual(stdout, "out [REDACTED] [REDACTED]\n")
                self.assertEqual(stderr, "err [REDACTED] [REDACTED]\n")
                self.assertNotIn(key, stdout + stderr)
                self.assertFalse(configs[-1].exists())
                run.assert_called_once()
        self.assertNotEqual(configs[0], configs[1], "Each invocation needs its own CLI configuration")

    def test_temporary_config_is_cleaned_when_child_launch_raises(self):
        configs = []

        def child(command, **kwargs):
            config = Path(kwargs["env"]["KAGGLE_CONFIG_DIR"])
            self.assertTrue(config.is_dir())
            configs.append(config)
            raise OSError("synthetic launch failure")

        with self.assertRaisesRegex(OSError, "synthetic launch failure"):
            self.invoke(effect=child)
        self.assertEqual(len(configs), 1)
        self.assertFalse(configs[0].exists())

    def test_invalid_profiles_fail_before_cli_discovery_or_launch(self):
        cases = {
            "malformed": b"{",
            "null": b"null",
            "list": b"[]",
            "missing_username": json.dumps({"key": self.selected["key"]}).encode(),
            "missing_key": b'{"username":"fixture"}',
            "empty_username": b'{"username":"","key":"FAKE_INVALID_KEY"}',
            "empty_key": b'{"username":"fixture","key":""}',
            "numeric_username": b'{"username":7,"key":"FAKE_INVALID_KEY"}',
            "numeric_key": b'{"username":"fixture","key":7}',
            "null_key": b'{"username":"fixture","key":null}',
            "invalid_utf8": b"\xff\xfe",
            "missing_file": None,
        }
        for name, content in cases.items():
            with self.subTest(profile=name):
                path = self.root / (name + ".json")
                if content is not None:
                    path.write_bytes(content)
                with mock.patch.object(remote.tempfile, "TemporaryDirectory") as config:
                    code, stdout, stderr, which, run = self.invoke(
                        environment={"PLOTPROOF_KAGGLE_PROFILE": str(path)})
                self.assertEqual(code, 2)
                self.assertIn("profile is missing or invalid", stdout)
                self.assertEqual(stderr, "")
                self.assertNotIn(self.selected["key"], stdout + stderr)
                self.assertNotIn("FAKE_INVALID_KEY", stdout + stderr)
                which.assert_not_called()
                run.assert_not_called()
                config.assert_not_called()

    def test_missing_cli_fails_before_temporary_configuration_or_launch(self):
        with mock.patch.object(remote.tempfile, "TemporaryDirectory") as config:
            code, stdout, stderr, which, run = self.invoke(executable=None)
        self.assertEqual(code, 2)
        self.assertIn("Install the official kaggle package", stdout)
        self.assertEqual(stderr, "")
        which.assert_called_once_with("kaggle")
        run.assert_not_called()
        config.assert_not_called()

    def test_no_arguments_fail_before_profile_read_or_cli_discovery(self):
        with (mock.patch.object(remote.Path, "read_text", side_effect=AssertionError("Unexpected credential read")) as read,
              mock.patch.object(remote.tempfile, "TemporaryDirectory") as config):
            code, stdout, stderr, which, run = self.invoke(arguments=[])
        self.assertEqual(code, 2)
        self.assertIn("Usage:", stdout)
        self.assertEqual(stderr, "")
        read.assert_not_called()
        which.assert_not_called()
        run.assert_not_called()
        config.assert_not_called()

    def test_selected_profile_accepts_utf8_bom(self):
        self.selected_path.write_text(json.dumps(self.selected), encoding="utf-8-sig")

        def child(command, **kwargs):
            self.assertEqual(kwargs["env"]["KAGGLE_USERNAME"], self.selected["username"])
            self.assertEqual(kwargs["env"]["KAGGLE_KEY"], self.selected["key"])
            return subprocess.CompletedProcess(command, 0, "", "")

        code, _, _, _, run = self.invoke(effect=child)
        self.assertEqual(code, 0)
        run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
