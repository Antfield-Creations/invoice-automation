"""Proton Drive access via rclone's `protondrive` backend.

The official `proton-drive` CLI (0.9.x) only supports browser login, which
cannot be automated headless; rclone's protondrive backend supports
username + password + TOTP (from PROTON_TOTP_SECRET) fully non-interactively.
Session tokens are persisted in ~/.config/rclone/rclone.conf.

Used to fetch the members CSV and to archive generated invoices in Proton
Drive. Member data never enters the git repository.
"""
import subprocess
from pathlib import Path
from typing import List

CLI = 'rclone'
REMOTE = 'proton'


def _run(args: List[str]) -> str:
    result = subprocess.run([CLI, *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"`{CLI} {' '.join(args)}` failed (exit {result.returncode}): {result.stderr.strip()}"
        )
    return result.stdout


def download(remote_path: str, local_dir: str | Path) -> Path:
    """Download a single file from Proton Drive into local_dir."""
    local_dir = Path(local_dir)
    local_dir.mkdir(parents=True, exist_ok=True)
    _run(['copy', f'{REMOTE}:{remote_path}', str(local_dir)])
    return local_dir / Path(remote_path).name


def upload(local_path: str | Path, remote_dir: str) -> None:
    """Upload a file or folder into a Proton Drive folder."""
    _run(['copy', str(local_path), f'{REMOTE}:{remote_dir}'])
