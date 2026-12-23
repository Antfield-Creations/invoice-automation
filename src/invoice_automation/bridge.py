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
import re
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


def _strip_ansi(text: str) -> str:
    """Remove ANSI escape sequences, null bytes, backspaces; normalise CR to LF.

    Bridge's CLI output arrives through a pty (spawned by pexpect), which
    injects terminal control characters into the stream: ANSI colour codes,
    null bytes, backspace characters from readline editing, and carriage
    returns instead of newlines. Without stripping these, the credential
    parsing regexes in parse_credentials() would fail to match real output
    lines. Empty lines are also dropped so that pty echo artifacts (blank
    prompt lines) don't interfere with line-based parsing.
    """
    text = text.replace('\x00', '').replace('\x08', '')
    text = re.sub(r'\x1b\[[0-9;]*[a-zA-Z]', '', text)
    text = text.replace('\r', '\n')
    lines = [line for line in text.split('\n') if line.strip()]
    return '\n'.join(lines)


def parse_credentials(raw: str) -> BridgeCredentials | None:
    """Parse Bridge CLI `info` output into IMAP/SMTP credentials.

    The info block lists Username/Password twice (IMAP block first, SMTP
    second). Real output lines start at column 0 with two spaces after the
    colon; pty echo fragments carry a ">>> " prompt prefix or single space.
    Returns None when fewer than two credential pairs are found.
    """
    clean = _strip_ansi(raw)
    users = re.findall(r'^Username:  (\S+)', clean, re.MULTILINE)
    passes = re.findall(r'^Password:  (\S+)', clean, re.MULTILINE)
    if len(users) < 2 or len(passes) < 2:
        return None
    return BridgeCredentials(
        imap_user=users[0],
        imap_pass=passes[0],
        smtp_user=users[1],
        smtp_pass=passes[1],
    )


def redact_output(raw: str) -> str:
    """Redact secrets from raw CLI output for safe logging."""
    clean = _strip_ansi(raw)
    return re.sub(r'(Username|Password|Two factor code):.*', r'\1: ***', clean)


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


def _run_cli_session(config: BridgeConfig, totp: str, raw_path: Path) -> str:
    """Run one login+info CLI session via pexpect, returning raw output.

    pexpect spawns the Bridge CLI under a pty and matches prompt patterns with
    expect(). login_wait and info_wait are used as expect() timeouts: a cold
    profile can take minutes to reach the 2FA prompt, so the timeout must be
    generous. All output is captured via child.logfile and written to raw_path
    for debugging.

    Raises CredentialsNotFoundError on timeout or EOF (triggers tenacity retry).
    """
    logger.debug('Spawning bridge CLI: {} --cli', config.bin_path)
    env = {
        **os.environ,
        'LD_LIBRARY_PATH': str(Path(config.bin_path).parent),
        'HOME': config.data_dir,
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
        logger.debug('Login complete, requesting info for {}', config.username)
        child.sendline(f'info {config.username}')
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
    return raw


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
    def credentials() -> BridgeCredentials:
        logger.debug('Computing fresh TOTP and starting CLI session...')
        totp = compute_totp(config.totp_secret)
        raw = _run_cli_session(config, totp, raw_path)
        creds = parse_credentials(raw)
        if creds is None:
            logger.warning('No credentials parsed from CLI output. Redacted output:\n{}', redact_output(raw)[-2000:])
            raise CredentialsNotFoundError(f'no credentials parsed (raw: {raw_path})')
        logger.success(
            'Bridge credentials obtained: IMAP={}, SMTP={}',
            creds.imap_user, creds.smtp_user,
        )
        return creds

    return credentials()
