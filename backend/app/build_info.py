"""The build this process runs from: the short commit of its checkout, read once at start-up.

None when the code is not a git checkout of the backend (an installed wheel, or a venv inside
another repository) or git cannot answer. Read locally, never over the network.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent


def read_commit(app_dir: Path = APP_DIR) -> str | None:
    try:
        top = subprocess.run(
            ["git", "-C", str(app_dir), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        head = subprocess.run(
            ["git", "-C", str(app_dir), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if top.returncode != 0 or head.returncode != 0:
        return None
    if Path(top.stdout.strip(), "backend", "app").resolve() != app_dir.resolve():
        return None
    return head.stdout.strip() or None


BUILD_COMMIT: str | None = read_commit()
