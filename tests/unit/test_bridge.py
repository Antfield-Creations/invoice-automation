"""Tests for bridge.py: credential parsing, redaction, config, retry logic."""
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from invoice_automation.bridge import (
    BridgeConfig,
    BridgeCredentials,
    BridgeError,
    CredentialsNotFoundError,
    check_binary,
    login_and_get_credentials,
    parse_credentials,
    redact_output,
)

# --- parse_credentials ---

VALID_OUTPUT = """\
Username:  imap_user_123
Password:  imap_pass_abc
Username:  smtp_user_456
Password:  smtp_pass_def
"""


def test_parse_credentials_valid():
    creds = parse_credentials(VALID_OUTPUT)
    assert creds is not None
    assert creds.imap_user == 'imap_user_123'
    assert creds.imap_pass == 'imap_pass_abc'
    assert creds.smtp_user == 'smtp_user_456'
    assert creds.smtp_pass == 'smtp_pass_def'


def test_parse_credentials_with_ansi_and_control_chars():
    raw = (
        '\x00\x1b[0;32mUsername:  imap_user_123\x1b[0m\r\n'
        '\x08Password:  imap_pass_abc\r\n'
        'Username:  smtp_user_456\r\n'
        'Password:  smtp_pass_def\r\n'
    )
    creds = parse_credentials(raw)
    assert creds is not None
    assert creds.imap_user == 'imap_user_123'
    assert creds.smtp_pass == 'smtp_pass_def'


def test_parse_credentials_ignores_pty_echo_fragments():
    # pty echo lines have ">>> " prefix or single space after colon — must not match.
    raw = """\
>>> Username: imap_user_123
Username: imap_user_123
Username:  imap_user_123
Password:  imap_pass_abc
Username:  smtp_user_456
Password:  smtp_pass_def
"""
    creds = parse_credentials(raw)
    assert creds is not None
    assert creds.imap_user == 'imap_user_123'


def test_parse_credentials_returns_none_when_insufficient():
    assert parse_credentials('Username:  only_one\nPassword:  only_one_pass\n') is None
    assert parse_credentials('') is None
    assert parse_credentials('no credentials here') is None


def test_parse_credentials_returns_none_with_only_one_pair():
    raw = 'Username:  user\nPassword:  pass\n'
    assert parse_credentials(raw) is None


# --- redact_output ---


def test_redact_output_masks_secrets():
    raw = 'Username:  secret_user\nPassword:  secret_pass\nTwo factor code: 123456\n'
    redacted = redact_output(raw)
    assert 'secret_user' not in redacted
    assert 'secret_pass' not in redacted
    assert '123456' not in redacted
    assert 'Username: ***' in redacted
    assert 'Password: ***' in redacted


def test_redact_output_strips_ansi():
    raw = '\x1b[0;31mUsername:  secret\x1b[0m\n'
    redacted = redact_output(raw)
    assert '\x1b' not in redacted
    assert 'secret' not in redacted


# --- BridgeConfig ---


def test_bridge_config_from_env(monkeypatch):
    monkeypatch.setenv('PROTON_USERNAME', 'user@example.com')
    monkeypatch.setenv('PROTON_PASSWORD', 'hunter2')
    monkeypatch.setenv('PROTON_TOTP_SECRET', 'ABC123')
    monkeypatch.setenv('BRIDGE_BIN', '/custom/bridge')
    monkeypatch.setenv('BRIDGE_DATA', '/custom/data')
    monkeypatch.setenv('BRIDGE_MAX_ATTEMPTS', '5')

    config = BridgeConfig.from_env()
    assert config.username == 'user@example.com'
    assert config.password == 'hunter2'
    assert config.totp_secret == 'ABC123'
    assert config.bin_path == '/custom/bridge'
    assert config.data_dir == '/custom/data'
    assert config.max_attempts == 5


def test_bridge_config_from_env_defaults(monkeypatch):
    monkeypatch.setenv('PROTON_USERNAME', 'user@example.com')
    monkeypatch.setenv('PROTON_PASSWORD', 'hunter2')
    monkeypatch.setenv('PROTON_TOTP_SECRET', 'ABC123')
    monkeypatch.delenv('BRIDGE_BIN', raising=False)
    monkeypatch.delenv('BRIDGE_DATA', raising=False)
    monkeypatch.delenv('BRIDGE_MAX_ATTEMPTS', raising=False)

    config = BridgeConfig.from_env()
    assert config.bin_path.endswith('/.local/bridge/usr/lib/protonmail/bridge/bridge')
    assert config.data_dir == str(Path.home())
    assert config.max_attempts == 3
    assert config.login_wait == 25
    assert config.info_wait == 20


def test_bridge_config_from_env_missing_var(monkeypatch):
    monkeypatch.delenv('PROTON_USERNAME', raising=False)
    monkeypatch.setenv('PROTON_PASSWORD', 'hunter2')
    monkeypatch.setenv('PROTON_TOTP_SECRET', 'ABC123')
    with pytest.raises(KeyError):
        BridgeConfig.from_env()


# --- BridgeCredentials ---


def test_credentials_to_env_lines():
    creds = BridgeCredentials(
        imap_user='imap_u', imap_pass='imap_p',
        smtp_user='smtp_u', smtp_pass='smtp_p',
    )
    lines = creds.to_env_lines()
    assert 'BRIDGE_IMAP_USER=imap_u\n' in lines
    assert 'BRIDGE_IMAP_PASS=imap_p\n' in lines
    assert 'BRIDGE_SMTP_USER=smtp_u\n' in lines
    assert 'BRIDGE_SMTP_PASS=smtp_p\n' in lines


# --- check_binary ---


def _make_config(**overrides):
    defaults = {
        'bin_path': '/fake/bridge',
        'data_dir': '/fake/data',
        'username': 'user@example.com',
        'password': 'hunter2',
        'totp_secret': 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ',
    }
    defaults.update(overrides)
    return BridgeConfig(**defaults)


def test_check_binary_success(monkeypatch):
    monkeypatch.setattr(
        subprocess, 'run',
        lambda *a, **kw: MagicMock(returncode=0, stdout='3.27.2', stderr=''),
    )
    check_binary(_make_config())  # must not raise


def test_check_binary_failure_raises(monkeypatch):
    monkeypatch.setattr(
        subprocess, 'run',
        lambda *a, **kw: MagicMock(returncode=1, stdout='', stderr='error while loading shared libraries'),
    )
    with pytest.raises(BridgeError, match='failed to start'):
        check_binary(_make_config())


# --- login_and_get_credentials (retry logic) ---


def test_login_success_first_attempt(monkeypatch, tmp_path):
    raw_path = tmp_path / 'raw.txt'

    monkeypatch.setattr(subprocess, 'run', lambda *a, **kw: MagicMock(returncode=0, stdout='ok', stderr=''))
    monkeypatch.setattr('invoice_automation.bridge._run_cli_session', lambda c, t, p: VALID_OUTPUT)

    creds = login_and_get_credentials(_make_config(), raw_path)
    assert creds.imap_user == 'imap_user_123'
    assert creds.smtp_pass == 'smtp_pass_def'


def test_login_retries_on_parse_failure(monkeypatch, tmp_path):
    raw_path = tmp_path / 'raw.txt'
    call_count = 0

    def fake_run_cli(config, totp, path):
        nonlocal call_count
        call_count += 1
        if call_count < 3:
            return 'no credentials here'
        return VALID_OUTPUT

    monkeypatch.setattr(subprocess, 'run', lambda *a, **kw: MagicMock(returncode=0, stdout='ok', stderr=''))
    monkeypatch.setattr('invoice_automation.bridge._run_cli_session', fake_run_cli)

    creds = login_and_get_credentials(_make_config(max_attempts=3), raw_path)
    assert creds.imap_user == 'imap_user_123'
    assert call_count == 3


def test_login_raises_after_max_attempts(monkeypatch, tmp_path):
    raw_path = tmp_path / 'raw.txt'

    monkeypatch.setattr(subprocess, 'run', lambda *a, **kw: MagicMock(returncode=0, stdout='ok', stderr=''))
    monkeypatch.setattr('invoice_automation.bridge._run_cli_session', lambda c, t, p: 'garbage')

    with pytest.raises(CredentialsNotFoundError):
        login_and_get_credentials(_make_config(max_attempts=2), raw_path)


def test_login_raises_on_binary_check_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(
        subprocess, 'run',
        lambda *a, **kw: MagicMock(returncode=1, stdout='', stderr='missing libs'),
    )
    with pytest.raises(BridgeError):
        login_and_get_credentials(_make_config(), tmp_path / 'raw.txt')


def test_run_cli_session_timeout_raises_credentials_not_found(monkeypatch, tmp_path):
    """pexpect.TIMEOUT during the session triggers CredentialsNotFoundError."""
    import pexpect

    raw_path = tmp_path / 'raw.txt'

    class FakeSpawn:
        def __init__(self, *a, **kw):
            self.logfile = None

        def expect(self, *a, **kw):
            raise pexpect.TIMEOUT('timed out')

        def sendline(self, *a):
            pass

        def close(self, force=False):
            pass

    monkeypatch.setattr(pexpect, 'spawn', FakeSpawn)
    monkeypatch.setattr(subprocess, 'run', lambda *a, **kw: MagicMock(returncode=0, stdout='ok', stderr=''))

    from invoice_automation.bridge import _run_cli_session

    with pytest.raises(CredentialsNotFoundError, match='Bridge CLI session failed'):
        _run_cli_session(_make_config(), '123456', raw_path)
