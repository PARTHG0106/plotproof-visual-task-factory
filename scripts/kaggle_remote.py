"""Run the installed Kaggle CLI with this project's credential profile.

The credential is loaded only into the child process environment. Notebook code
and metadata do not contain it. Do not use CLI commands that print credentials.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    args = sys.argv[1:]
    if not args:
        print("Usage: python scripts/kaggle_remote.py <kaggle CLI arguments>")
        return 2
    profile_path = Path(os.environ.get(
        "PLOTPROOF_KAGGLE_PROFILE", str(PROJECT_ROOT / "kaggle-nilesh.json")
    ))
    try:
        profile = json.loads(profile_path.read_text(encoding="utf-8-sig"))
        username, key = profile["username"], profile["key"]
        if not isinstance(username, str) or not isinstance(key, str) or not username or not key:
            raise ValueError("empty credential field")
    except (OSError, ValueError, KeyError, TypeError):
        print("The Kaggle profile is missing or invalid; no credential values were printed.")
        return 2

    executable = shutil.which("kaggle")
    if not executable:
        print("Install the official kaggle package in your Python environment first.")
        return 2

    env = os.environ.copy()
    env["KAGGLE_USERNAME"] = username
    env["KAGGLE_KEY"] = key
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"

    # A fresh private configuration directory avoids other account profiles.
    config_dir = PROJECT_ROOT / ".local" / "kaggle-config"
    config_dir.mkdir(parents=True, exist_ok=True)
    env["KAGGLE_CONFIG_DIR"] = str(config_dir)
    env.pop("KAGGLE_API_TOKEN", None)

    result = subprocess.run(
        [executable, *args], env=env, capture_output=True,
        text=True, encoding="utf-8", errors="replace", check=False,
    )
    for output, stream in ((result.stdout, sys.stdout), (result.stderr, sys.stderr)):
        if output:
            print(output.replace(key, "[REDACTED]"), end="", file=stream)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
