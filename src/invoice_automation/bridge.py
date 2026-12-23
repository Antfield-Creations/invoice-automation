"""Proton Mail Bridge CLI interaction: login, credential parsing, retries.

Bridge's CLI is an interactive prompt that requires a pty. We use pexpect to
spawn it, match prompt patterns with expect(), and capture output. The mailbox
unlock is per-process, so login and info must run in the SAME session. On a
cold profile the 2FA prompt can take minutes to appear, making a TOTP computed
at session start stale (Proton auth error 8002); retries run on a warm profile
and reach the prompt within seconds.

All retry logic uses tenacity. The shell scripts under scripts/ are thin
wrappers around this module.
"""
import io
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pexpect
from loguru import logger
from tenacity import retry, stop_after_attempt, wait_fixed

from .totp import compute_totp


class BridgeError(Exception):
    """Bridge binary failed to start or login could not be completed."""


class CredentialsNotFoundError(Exception):
    """No credentials could be parsed from the Bridge CLI output."""


@dataclass(frozen=True)
class BridgeConfig:
    bin_path: str
    data_dir: str
    username: str
    password: str
    totp_secret: str
    login_wait: int = 25
    info_wait: int = 20
    max_attempts: int = 3

    @classmethod
    def from_env(cls) -> 'BridgeConfig':
        home = str(Path.home())
        return cls(
            bin_path=os.environ.get('BRIDGE_BIN', f'{home}/.local/bridge/usr/lib/protonmail/bridge/bridge'),
            data_dir=os.environ.get('BRIDGE_DATA', home),
            username=os.environ['PROTON_USERNAME'],
            password=os.environ['PROTON_PASSWORD'],
            totp_secret=os.environ['PROTON_TOTP_SECRET'],
            login_wait=int(os.environ.get('BRIDGE_LOGIN_WAIT', '25')),
            info_wait=int(os.environ.get('BRIDGE_INFO_WAIT', '20')),
            max_attempts=int(os.environ.get('BRIDGE_MAX_ATTEMPTS', '3')),
        )


@dataclass(frozen=True)
class BridgeCredentials:
    imap_user: str
    imap_pass: str
    smtp_user: str
    smtp_pass: str

    def to_env_lines(self) -> str:
        """Format as NAME=value lines for `eval` or $GITHUB_ENV.

        Bridge app passwords are URL-safe tokens ([A-Za-z0-9_-]), so no
        quoting is needed.
        """
        return (
            f'BRIDGE_IMAP_USER={self.imap_user}\n'
            f'BRIDGE_IMAP_PASS={self.imap_pass}\n'
            f'BRIDGE_SMTP_USER={self.smtp_user}\n'
            f'BRIDGE_SMTP_PASS={self.smtp_pass}\n'
        )


def check_binary(config: BridgeConfig) -> None:
    """Precheck that the bridge binary starts (raises BridgeError on failure).

    A missing system library kills the CLI silently, which would otherwise
    surface only as a broken pipe during login.
    """
    logger.debug('Checking bridge binary: {}', config.bin_path)
    env = {**os.environ, 'LD_LIBRARY_PATH': str(Path(config.bin_path).parent), 'HOME': config.data_dir}
    result = subprocess.run([config.bin_path, '--version'], capture_output=True, text=True, env=env)
    if result.returncode != 0:
        tail = '\n'.join((result.stderr or result.stdout).splitlines()[-5:])
        logger.error('Bridge binary check failed: {}', config.bin_path)
        raise BridgeError(f'bridge binary {config.bin_path} failed to start (missing system libraries?):\n{tail}')
    logger.debug('Bridge binary OK: {}', result.stdout.strip())


def _run_cli_session(config: BridgeConfig, totp: str, raw_path: Path) -> BridgeCredentials:
    """Run one login+info CLI session via pexpect, returning parsed credentials.

    Uses pexpect capture groups to extract credentials directly from the
    output stream — no post-hoc regex parsing. TERM=dumb is set to suppress
    ANSI color codes. Whitespace is matched with \\s+ to tolerate formatting
    changes in Bridge's output.

    Raw output is still captured via child.logfile and written to raw_path
    for debugging failed attempts.

    Raises CredentialsNotFoundError on timeout, EOF, or missing credentials
    (triggers tenacity retry).
    """
    logger.debug('Spawning bridge CLI: {} --cli (TERM=dumb)', config.bin_path)
    env = {
        **os.environ,
        'LD_LIBRARY_PATH': str(Path(config.bin_path).parent),
        'HOME': config.data_dir,
        'TERM': 'dumb',
        'NO_COLOR': '1',
    }
    log = io.StringIO()
    child = pexpect.spawn(
        config.bin_path, ['--cli'],
        env=env, encoding='utf-8', timeout=config.login_wait,
    )
    child.logfile = log
    try:
        logger.debug('Waiting for initial prompt...')
        child.expect('>>> ')
        logger.debug('Sending login command for {}', config.username)
        child.sendline('login')
        child.expect([r'Username:', r'Email:', r'login:', r'username:'])
        child.sendline(config.username)
        child.expect([r'Password:', r'password:'])
        child.sendline(config.password)
        logger.debug('Waiting for 2FA prompt...')
        child.expect([r'Two.factor', r'2FA', r'TOTP', r'code:', r'Authenticator', r'authenticator'])
        child.sendline(totp)
        # Wait for login to complete — cold profile can be slow (update check).
        logger.debug('Waiting for login to complete (timeout: {}s)...', config.login_wait)
        child.expect('>>> ', timeout=config.login_wait)

        # Extract credentials using pexpect capture groups.
        # \s+ tolerates any whitespace (1 space, 2 spaces, tabs) — stable
        # against formatting changes in Bridge's output.
        logger.debug('Requesting info for {}', config.username)
        child.sendline(f'info {config.username}')

        # IMAP block first, then SMTP block.
        child.expect(r'Username:\s+(\S+)')
        imap_user = child.match.group(1)
        child.expect(r'Password:\s+(\S+)')
        imap_pass = child.match.group(1)
        child.expect(r'Username:\s+(\S+)')
        smtp_user = child.match.group(1)
        child.expect(r'Password:\s+(\S+)')
        smtp_pass = child.match.group(1)

        child.expect('>>> ', timeout=config.info_wait)
        child.sendline('exit')
        child.expect(pexpect.EOF, timeout=5)
        logger.debug('CLI session completed')
    except (pexpect.TIMEOUT, pexpect.EOF) as e:
        raw = log.getvalue()
        raw_path.write_text(raw)
        logger.error('CLI session failed: {}. Raw output: {}', e, raw_path)
        raise CredentialsNotFoundError(
            f'Bridge CLI session failed: {e} (raw: {raw_path})'
        ) from e
    finally:
        child.close(force=True)

    raw = log.getvalue()
    raw_path.write_text(raw)
    logger.debug('CLI session output written to {}', raw_path)

    creds = BridgeCredentials(
        imap_user=imap_user,
        imap_pass=imap_pass,
        smtp_user=smtp_user,
        smtp_pass=smtp_pass,
    )
    logger.success('Credentials extracted: IMAP={}, SMTP={}', imap_user, smtp_user)
    return creds


def login_and_get_credentials(config: BridgeConfig, raw_path: Path) -> BridgeCredentials:
    """Log in to Bridge and parse the generated IMAP/SMTP credentials.

    Retries up to config.max_attempts times with a fixed delay: a cold profile
    can take minutes to reach the 2FA prompt, making the TOTP stale (Proton
    auth error 8002). Retries run on a warm profile. The TOTP is computed
    fresh on every attempt.
    """
    logger.info('Starting Bridge login for {} (max {} attempts)', config.username, config.max_attempts)
    check_binary(config)

    @retry(
        stop=stop_after_attempt(config.max_attempts),
        wait=wait_fixed(5),
        before_sleep=lambda rs: logger.warning(
            'Attempt {}/{} failed: {}. Retrying in 5s...',
            rs.attempt_number, config.max_attempts, rs.outcome.exception(),
        ),
        reraise=True,
    )
    def _attempt() -> BridgeCredentials:
        logger.debug('Computing fresh TOTP and starting CLI session...')
        totp = compute_totp(config.totp_secret)
        return _run_cli_session(config, totp, raw_path)

    return _attempt()
