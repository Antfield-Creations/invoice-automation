"""Entry point: log in to Proton Mail Bridge and print IMAP/SMTP credentials.

Prints NAME=value lines to stdout, usable with `eval "$(...)"` locally or
appended to $GITHUB_ENV in CI. The raw CLI output (which contains the
generated app password) is written to the user cache dir, outside the repo.

Usage:
    uv run python src/bridge_main.py              # print credentials
    uv run python src/bridge_main.py >> "$GITHUB_ENV"  # in CI
"""
import logging
import os
import sys
from pathlib import Path

from invoice_automation.bridge import BridgeConfig, BridgeError, CredentialsNotFoundError, login_and_get_credentials

logging.basicConfig(level=logging.INFO, format='%(message)s', stream=sys.stderr)
logger = logging.getLogger(__name__)


def main() -> int:
    cache_dir = Path(os.environ.get('XDG_CACHE_HOME', str(Path.home() / '.cache'))) / 'invoice-automation'
    cache_dir.mkdir(parents=True, exist_ok=True)
    raw_path = cache_dir / 'bridge-info-raw.txt'

    try:
        config = BridgeConfig.from_env()
    except KeyError as e:
        print(f'missing required environment variable: {e}', file=sys.stderr)
        return 1

    try:
        creds = login_and_get_credentials(config, raw_path)
    except BridgeError as e:
        print(str(e), file=sys.stderr)
        return 1
    except CredentialsNotFoundError as e:
        print(str(e), file=sys.stderr)
        return 1

    sys.stdout.write(creds.to_env_lines())
    return 0


if __name__ == '__main__':
    sys.exit(main())
