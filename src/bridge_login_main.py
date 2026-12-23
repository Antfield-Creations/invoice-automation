"""Entry point: one-time login of Proton Mail Bridge via its CLI.

After login the session persists in Bridge's data dir under the real home,
so `bridge --noninteractive` (make bridge-up) works headless from then on.
Run `make bridge-setup` once first (headless keychain).

Usage:
    uv run python src/bridge_login_main.py
"""
import logging
import os
import sys
from pathlib import Path

import pexpect

from invoice_automation.bridge import BridgeConfig, BridgeError, check_binary
from invoice_automation.totp import compute_totp

logging.basicConfig(level=logging.INFO, format='%(message)s', stream=sys.stderr)
logger = logging.getLogger(__name__)


def main() -> int:
    try:
        config = BridgeConfig.from_env()
    except KeyError as e:
        print(f'missing required environment variable: {e}', file=sys.stderr)
        return 1

    try:
        check_binary(config)
    except BridgeError as e:
        print(str(e), file=sys.stderr)
        return 1

    Path(config.data_dir).mkdir(parents=True, exist_ok=True)
    totp = compute_totp(config.totp_secret)

    env = {
        **os.environ,
        'LD_LIBRARY_PATH': str(Path(config.bin_path).parent),
        'HOME': config.data_dir,
    }
    child = pexpect.spawn(
        config.bin_path, ['--cli'],
        env=env, encoding='utf-8', timeout=config.login_wait,
    )
    try:
        child.expect('>>> ')
        child.sendline('login')
        child.expect([r'Username:', r'Email:', r'login:', r'username:'])
        child.sendline(config.username)
        child.expect([r'Password:', r'password:'])
        child.sendline(config.password)
        child.expect([r'Two.factor', r'2FA', r'TOTP', r'code:', r'Authenticator', r'authenticator'])
        child.sendline(totp)
        child.expect('>>> ', timeout=config.login_wait)
        child.sendline('exit')
        child.expect(pexpect.EOF, timeout=5)
    except (pexpect.TIMEOUT, pexpect.EOF) as e:
        print(f'Bridge login failed: {e}', file=sys.stderr)
        return 1
    finally:
        child.close()

    return 0


if __name__ == '__main__':
    sys.exit(main())
