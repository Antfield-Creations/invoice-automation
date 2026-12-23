"""Proton Drive access via rclone's `protondrive` backend.

The official `proton-drive` CLI (0.9.x) only supports browser login, which
cannot be automated headless; rclone's protondrive backend supports
username + password + TOTP (from PROTON_TOTP_SECRET) fully non-interactively.
Session tokens are persisted in ~/.config/rclone/rclone.conf.

A file-based remote is used (not env-var-only config) so the session token
persists in rclone.conf and is reused by every rclone call within a run.
Env-var-only config cannot save tokens: every call then re-authenticates with
2FA, and Proton starts rejecting the repeated logins (auth error 8002) after
a few attempts in a short window.

Used to fetch the members CSV and to archive generated invoices in Proton
Drive. Member data never enters the git repository.
"""
import os
import subprocess
from pathlib import Path
from typing import List

from loguru import logger
from tenacity import retry, stop_after_attempt, wait_fixed

CLI = 'rclone'
REMOTE = 'proton'


class DriveAuthError(Exception):
    """Proton Drive authentication failed after retries."""


def _run(args: List[str]) -> str:
    result = subprocess.run([CLI, *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"`{CLI} {' '.join(args)}` failed (exit {result.returncode}): {result.stderr.strip()}"
        )
    return result.stdout


def _run_ok(args: List[str]) -> bool:
    """Run an rclone command, returning True on success, False on failure."""
    result = subprocess.run([CLI, *args], capture_output=True, text=True)
    return result.returncode == 0


def ensure_remote() -> None:
    """Create the file-based 'proton' rclone remote if it does not exist.

    Reads PROTON_USERNAME / PROTON_PASSWORD / PROTON_TOTP_SECRET from the
    environment. The config file contains the reversibly-obscured password
    and TOTP secret — do not commit it or store it in the CI cache.
    """
    existing = _run(['listremotes']).splitlines()
    if f'{REMOTE}:' in existing:
        logger.debug('rclone remote "{}" already configured', REMOTE)
        return
    logger.info('Creating rclone remote "{}" (protondrive backend)...', REMOTE)
    username = os.environ['PROTON_USERNAME']
    password = os.environ['PROTON_PASSWORD']
    totp_secret = os.environ['PROTON_TOTP_SECRET'].replace(' ', '')
    obscure_pw = _run(['obscure', password]).strip()
    obscure_totp = _run(['obscure', totp_secret]).strip()
    _run([
        'config', 'create', REMOTE, 'protondrive',
        'username', username,
        'password', obscure_pw,
        'otp_secret_key', obscure_totp,
    ])
    logger.success('rclone remote "{}" created', REMOTE)


@retry(
    stop=stop_after_attempt(3),
    wait=wait_fixed(5),
    before_sleep=lambda rs: logger.warning(
        'Drive session check attempt {}/3 failed: {}. Retrying in 5s...',
        rs.attempt_number, rs.outcome.exception(),
    ),
    reraise=True,
)
def _check_session() -> None:
    logger.debug('Checking Proton Drive session: rclone lsd {}:', REMOTE)
    if not _run_ok(['lsd', f'{REMOTE}:']):
        raise DriveAuthError('proton drive session check failed')
    logger.debug('Proton Drive session OK')


def check_session() -> None:
    """Verify the Proton Drive session with retries.

    A fresh 2FA auth can transiently fail with Proton error 8002; retries
    run on a warm session.
    """
    logger.info('Verifying Proton Drive session...')
    ensure_remote()
    try:
        _check_session()
        logger.success('Proton Drive session verified')
    except DriveAuthError:
        logger.error('Proton Drive session FAILED after retries')
        raise DriveAuthError('proton drive session FAILED after retries') from None


def download(remote_path: str, local_dir: str | Path) -> Path:
    """Download a single file from Proton Drive into local_dir."""
    local_dir = Path(local_dir)
    local_dir.mkdir(parents=True, exist_ok=True)
    _run(['copy', f'{REMOTE}:{remote_path}', str(local_dir)])
    return local_dir / Path(remote_path).name


def upload(local_path: str | Path, remote_dir: str) -> None:
    """Upload a file or folder into a Proton Drive folder."""
    _run(['copy', str(local_path), f'{REMOTE}:{remote_dir}'])
