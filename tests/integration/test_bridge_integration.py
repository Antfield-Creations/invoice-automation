"""Integration test for bridge.py: pexpect interaction with a fake Bridge CLI.

Unlike tests/unit/test_bridge.py (which mocks _run_cli_session), this test
runs the real pexpect code against tests/integration/fake_bridge_cli.py —
a script that mimics the Bridge CLI prompt flow. This exercises:

    pexpect.spawn -> expect('>>> ') -> sendline('login') -> expect prompts
    -> sendline credentials -> expect('>>> ') -> sendline('info ...')
    -> parse_credentials(raw_output)

No real Proton credentials or Bridge binary needed.
"""
import sys
from pathlib import Path

import pytest

from invoice_automation.bridge import (
    BridgeConfig,
    CredentialsNotFoundError,
    login_and_get_credentials,
)

INTEGRATION_DIR = Path(__file__).resolve().parent
FAKE_CLI = INTEGRATION_DIR / 'fake_bridge_cli.py'

# RFC 6238 test seed (same as tests/unit/test_totp.py)
TOTP_SECRET = 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ'


def _make_config(**overrides) -> BridgeConfig:
    defaults = {
        'bin_path': str(FAKE_CLI),
        'data_dir': '/tmp/fake-bridge-data',
        'username': 'user@example.com',
        'password': 'hunter2',
        'totp_secret': TOTP_SECRET,
        'login_wait': 5,
        'info_wait': 5,
        'max_attempts': 1,
    }
    defaults.update(overrides)
    return BridgeConfig(**defaults)


def test_bridge_login_success(tmp_path):
    """Full pexpect login flow against fake CLI: credentials parsed correctly."""
    raw_path = tmp_path / 'raw.txt'
    config = _make_config()

    creds = login_and_get_credentials(config, raw_path)

    assert creds.imap_user == 'imap_user_123'
    assert creds.imap_pass == 'imap_pass_abc'
    assert creds.smtp_user == 'smtp_user_456'
    assert creds.smtp_pass == 'smtp_pass_def'

    # Raw output was written for debugging
    assert raw_path.exists()
    raw = raw_path.read_text()
    assert 'imap_user_123' in raw


def test_bridge_login_failure_no_credentials(tmp_path):
    """Fake CLI in --fail-login mode: no credentials in output, raises after retries."""
    raw_path = tmp_path / 'raw.txt'

    # Point bin_path to a wrapper that adds --fail-login
    wrapper = tmp_path / 'fake_bridge_fail.sh'
    wrapper.write_text(f'#!/bin/sh\nexec {sys.executable} {FAKE_CLI} --fail-login "$@"\n')
    wrapper.chmod(0o755)

    config = _make_config(bin_path=str(wrapper), max_attempts=2)

    with pytest.raises(CredentialsNotFoundError):
        login_and_get_credentials(config, raw_path)


def test_bridge_login_timeout(tmp_path):
    """Fake CLI that never responds: pexpect times out, raises CredentialsNotFoundError."""
    raw_path = tmp_path / 'raw.txt'

    # Wrapper that sleeps forever instead of responding
    wrapper = tmp_path / 'fake_bridge_hang.sh'
    wrapper.write_text('#!/bin/sh\nsleep 5\n')
    wrapper.chmod(0o755)

    config = _make_config(bin_path=str(wrapper), login_wait=1, max_attempts=1)

    with pytest.raises(CredentialsNotFoundError, match='Bridge CLI session failed'):
        login_and_get_credentials(config, raw_path)


def test_bridge_check_binary_failure(tmp_path):
    """Binary that exits non-zero on --version: BridgeError raised."""
    from invoice_automation.bridge import BridgeError

    raw_path = tmp_path / 'raw.txt'

    wrapper = tmp_path / 'fake_bridge_broken.sh'
    wrapper.write_text('#!/bin/sh\nexit 1\n')
    wrapper.chmod(0o755)

    config = _make_config(bin_path=str(wrapper))

    with pytest.raises(BridgeError, match='failed to start'):
        login_and_get_credentials(config, raw_path)
