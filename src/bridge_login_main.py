"""Entry point: one-time login of Proton Mail Bridge via its CLI.

After login the session persists in Bridge's data dir under the real home,
so `bridge --noninteractive` (make bridge-up) works headless from then on.
Run `make bridge-setup` once first (headless keychain).

Usage:
    uv run python src/bridge_login_main.py
"""
import logging
import os
import subprocess
import sys
from pathlib import Path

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
    cmd = [
        'script', '-qec',
        f'env LD_LIBRARY_PATH={Path(config.bin_path).parent} HOME={config.data_dir} {config.bin_path} --cli',
        '/dev/null',
    ]
    proc = subprocess.Popen(
        cmd, stdin=subprocess.PIPE, env=env, text=True,
    )
    assert proc.stdin is not None
    proc.stdin.write(f'login\n{config.username}\n{config.password}\n{totp}\n')
    proc.stdin.flush()
    proc.wait()
    return proc.returncode


if __name__ == '__main__':
    sys.exit(main())
