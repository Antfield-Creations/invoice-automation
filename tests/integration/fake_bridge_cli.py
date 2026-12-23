#!/usr/bin/env python3
"""Fake Proton Mail Bridge CLI for integration testing.

Mimics the interactive prompt flow of `bridge --cli` so the pexpect-based
login code in bridge.py can be tested end-to-end without a real Bridge
binary or Proton credentials.

Usage: fake-bridge-cli [--fail-login] [--slow]
  --fail-login  Simulate auth failure (no credentials in info output)
  --slow        Add delays to simulate a cold profile
"""
import sys
import time

FAKE_IMAP_USER = 'imap_user_123'
FAKE_IMAP_PASS = 'imap_pass_abc'
FAKE_SMTP_USER = 'smtp_user_456'
FAKE_SMTP_PASS = 'smtp_pass_def'


def main():
    if '--version' in sys.argv:
        print('Proton Mail Bridge 3.27.2 (fake)', flush=True)
        return 0

    fail_login = '--fail-login' in sys.argv
    slow = '--slow' in sys.argv

    def prompt(text='>>> '):
        print(text, end='', flush=True)

    def read_line():
        return sys.stdin.readline().rstrip('\n')

    prompt()
    while True:
        line = read_line()
        if not line:
            break

        if line == 'login':
            prompt('Username: ')
            read_line()  # username
            prompt('Password: ')
            read_line()  # password
            prompt('Two factor code: ')
            read_line()  # totp
            if slow:
                time.sleep(0.5)
            if fail_login:
                print('Login failed: authentication error', flush=True)
            else:
                print('Login successful', flush=True)
            prompt()

        elif line.startswith('info '):
            if fail_login:
                print('Not logged in', flush=True)
            else:
                print(f'Username:  {FAKE_IMAP_USER}', flush=True)
                print(f'Password:  {FAKE_IMAP_PASS}', flush=True)
                print(f'Username:  {FAKE_SMTP_USER}', flush=True)
                print(f'Password:  {FAKE_SMTP_PASS}', flush=True)
            prompt()

        elif line == 'exit':
            break

        else:
            print(f'Unknown command: {line}', flush=True)
            prompt()

    return 0


if __name__ == '__main__':
    sys.exit(main())
