import subprocess

import pytest

from invoice_automation import drive
from invoice_automation.drive import DriveAuthError


class _Result:
    def __init__(self, returncode=0, stdout='ok', stderr=''):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_download_invokes_rclone_and_returns_local_path(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(
        subprocess, 'run',
        lambda args, **kw: calls.append(args) or _Result(),
    )

    path = drive.download('/Ledenadministratie.ods', tmp_path / 'work')

    assert calls == [['rclone', 'copy', 'proton:/Ledenadministratie.ods', str(tmp_path / 'work')]]
    assert path == tmp_path / 'work' / 'Ledenadministratie.ods'


def test_upload_invokes_rclone(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(
        subprocess, 'run',
        lambda args, **kw: calls.append(args) or _Result(),
    )

    drive.upload(tmp_path / 'out', '/Ledenfacturen')

    assert calls == [['rclone', 'copy', str(tmp_path / 'out'), 'proton:/Ledenfacturen']]


def test_cli_failure_raises_runtime_error(monkeypatch):
    monkeypatch.setattr(
        subprocess, 'run',
        lambda args, **kw: _Result(returncode=1, stderr='not logged in'),
    )

    with pytest.raises(RuntimeError, match='not logged in'):
        drive.download('/Ledenadministratie.ods', '/tmp/x')


# --- ensure_remote ---


def test_ensure_remote_skips_when_already_configured(monkeypatch):
    monkeypatch.setattr(
        subprocess, 'run',
        lambda args, **kw: _Result(stdout='proton:\nother:\n'),
    )
    # Should not raise and should not call config create.
    drive.ensure_remote()


def test_ensure_remote_creates_when_missing(monkeypatch):
    calls = []

    def fake_run(args, **kw):
        calls.append(args)
        if args == ['rclone', 'listremotes']:
            return _Result(stdout='other:\n')
        if args == ['rclone', 'obscure', 'hunter2']:
            return _Result(stdout='obscured_pw\n')
        if args == ['rclone', 'obscure', 'ABC123']:
            return _Result(stdout='obscured_totp\n')
        return _Result()

    monkeypatch.setattr(subprocess, 'run', fake_run)
    monkeypatch.setenv('PROTON_USERNAME', 'user@example.com')
    monkeypatch.setenv('PROTON_PASSWORD', 'hunter2')
    monkeypatch.setenv('PROTON_TOTP_SECRET', 'ABC 123')

    drive.ensure_remote()

    config_calls = [c for c in calls if c[1] == 'config']
    assert len(config_calls) == 1
    assert config_calls[0] == [
        'rclone', 'config', 'create', 'proton', 'protondrive',
        'username', 'user@example.com',
        'password', 'obscured_pw',
        'otp_secret_key', 'obscured_totp',
    ]


def test_ensure_remote_strips_spaces_from_totp_secret(monkeypatch):
    calls = []

    def fake_run(args, **kw):
        calls.append(args)
        if args == ['rclone', 'listremotes']:
            return _Result(stdout='')
        if args[1] == 'obscure':
            return _Result(stdout='obscured\n')
        return _Result()

    monkeypatch.setattr(subprocess, 'run', fake_run)
    monkeypatch.setenv('PROTON_USERNAME', 'user@example.com')
    monkeypatch.setenv('PROTON_PASSWORD', 'hunter2')
    monkeypatch.setenv('PROTON_TOTP_SECRET', 'ABCD EFGH IJKL')

    drive.ensure_remote()

    obscure_calls = [c for c in calls if c[1] == 'obscure']
    # TOTP secret must have spaces stripped before obscuring.
    totp_call = [c for c in obscure_calls if 'ABCDEFGHIJKL' in c]
    assert len(totp_call) == 1


# --- check_session ---


def test_check_session_success(monkeypatch):
    monkeypatch.setattr(
        subprocess, 'run',
        lambda args, **kw: _Result(stdout='proton:\n') if args[1] == 'listremotes' else _Result(),
    )
    drive.check_session()  # must not raise


def test_check_session_retries_on_transient_failure(monkeypatch):
    call_count = 0

    def fake_run(args, **kw):
        nonlocal call_count
        if args[1] == 'listremotes':
            return _Result(stdout='proton:\n')
        if args[1] == 'lsd':
            call_count += 1
            if call_count < 3:
                return _Result(returncode=1, stderr='error 8002')
            return _Result()
        return _Result()

    monkeypatch.setattr(subprocess, 'run', fake_run)
    monkeypatch.setattr('time.sleep', lambda s: None)

    drive.check_session()
    assert call_count == 3


def test_check_session_raises_after_retries_exhausted(monkeypatch):
    monkeypatch.setattr(
        subprocess, 'run',
        lambda args, **kw: _Result(stdout='proton:\n') if args[1] == 'listremotes' else _Result(returncode=1),
    )
    monkeypatch.setattr('time.sleep', lambda s: None)

    with pytest.raises(DriveAuthError, match='FAILED'):
        drive.check_session()
