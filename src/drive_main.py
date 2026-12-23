"""Entry point: verify the Proton Drive rclone session.

Creates the file-based 'proton' remote if missing, then verifies the session
with retries (a fresh 2FA auth can transiently fail with Proton error 8002).

Usage:
    uv run python src/drive_main.py --check
"""
import argparse
import logging
import sys

from invoice_automation.drive import DriveAuthError, check_session, ensure_remote

logging.basicConfig(level=logging.INFO, format='%(message)s', stream=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(prog='drive_main')
    parser.add_argument('--check', action='store_true', help='Verify the session with rclone lsd')
    args = parser.parse_args()

    try:
        ensure_remote()
        if args.check:
            check_session()
            print('proton drive session OK')
    except DriveAuthError as e:
        print(str(e), file=sys.stderr)
        return 1
    except KeyError as e:
        print(f'missing required environment variable: {e}', file=sys.stderr)
        return 1

    return 0


if __name__ == '__main__':
    sys.exit(main())
