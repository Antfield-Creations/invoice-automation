"""Entry point: verify the Proton Drive rclone session.

Creates the file-based 'proton' remote if missing, then verifies the session
with retries (a fresh 2FA auth can transiently fail with Proton error 8002).

Usage:
    uv run python src/drive_main.py --check
"""
import argparse
import os
import sys

from loguru import logger

from invoice_automation.drive import DriveAuthError, check_session, ensure_remote

logger.remove()
logger.add(sys.stderr, format='{time:HH:mm:ss} | {level:8} | {message}', level=os.environ.get('LOG_LEVEL', 'INFO'))


def main() -> int:
    parser = argparse.ArgumentParser(prog='drive_main')
    parser.add_argument('--check', action='store_true', help='Verify the session with rclone lsd')
    args = parser.parse_args()

    try:
        ensure_remote()
        if args.check:
            check_session()
    except DriveAuthError as e:
        logger.error('{}', e)
        return 1
    except KeyError as e:
        logger.error('Missing required environment variable: {}', e)
        return 1

    return 0


if __name__ == '__main__':
    sys.exit(main())
