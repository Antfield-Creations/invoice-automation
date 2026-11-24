import subprocess

import pytest

from invoice_automation import drive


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

    path = drive.download('/Ledenadministratie.csv', tmp_path / 'work')

    assert calls == [['rclone', 'copy', 'proton:/Ledenadministratie.csv', str(tmp_path / 'work')]]
    assert path == tmp_path / 'work' / 'Ledenadministratie.csv'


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
        drive.download('/Ledenadministratie.csv', '/tmp/x')
