"""Entry point: log in to Proton Mail Bridge and print IMAP/SMTP credentials.

Prints NAME=value lines to stdout, usable with `eval "$(...)"` locally or
appended to $GITHUB_ENV in CI. The raw CLI output (which contains the
generated app password) is written to the user cache dir, outside the repo.

Usage:
    uv run python src/bridge_main.py              # print credentials
    uv run python src/bridge_main.py >> "$GITHUB_ENV"  # in CI
"""
import os
import sys
from pathlib import Path

from loguru import logger

from invoice_automation.bridge import BridgeConfig, BridgeError, CredentialsNotFoundError, login_and_get_credentials

# Log to stderr with a clean format (stdout is reserved for NAME=value output).
logger.remove()
logger.add(sys.stderr, format='{time:HH:mm:ss} | {level:8} | {message}', level=os.environ.get('LOG_LEVEL', 'INFO'))


def main() -> int:
    cache_dir = Path(os.environ.get('XDG_CACHE_HOME', str(Path.home() / '.cache'))) / 'invoice-automation'
    cache_dir.mkdir(parents=True, exist_ok=True)
    raw_path = cache_dir / 'bridge-info-raw.txt'

    try:
        config = BridgeConfig.from_env()
    except KeyError as e:
        logger.error('Missing required environment variable: {}', e)
        return 1

    try:
        creds = login_and_get_credentials(config, raw_path)
    except (BridgeError, CredentialsNotFoundError) as e:
        logger.error('{}', e)
        return 1

    sys.stdout.write(creds.to_env_lines())
    return 0


if __name__ == '__main__':
    sys.exit(main())
