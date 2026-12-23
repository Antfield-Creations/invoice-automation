import csv
import datetime

import pytest

from invoice_automation import cli, drive

CONFIG = """
sender:
  name: Atelier Miereveld
  email: ateliermiereveld@proton.me
invoice:
  id_prefix: AM
  template: invoice.html
  amount: "EUR 25,00"
  year:
  month:
templates_dir: {templates}
drive:
  members_path: /Ledenadministratie.ods
  template_path: /factuurtemplate.odt
  archive_root: /Ledenfacturen
recipients:
  active_values: [Ja]
mail:
  subject: "Contributie {{year}}-{{month}}"
  body: "Beste {{name}}, factuur {{invoice_id}} voor {{month}}/{{year}}"
"""

MEMBERS_CSV = (
    'Naam,E-mailadres,Adres,Postcode,Woonplaats,Actief\n'
    'Piet Puk,piet@example.com,Hoofdstraat 1,1234AB,Amsterdam,Ja\n'
    'Klaas Klaassen,klaas@example.com,Keukenweg 2,5678CD,Rotterdam,Nee\n'
)

MEMBERS_ROWS = [
    ['Naam', 'E-mailadres', 'Adres', 'Postcode', 'Woonplaats', 'Actief'],
    ['Piet Puk', 'piet@example.com', 'Hoofdstraat 1', '1234AB', 'Amsterdam', 'Ja'],
    ['Klaas Klaassen', 'klaas@example.com', 'Keukenweg 2', '5678CD', 'Rotterdam', 'Nee'],
]

TEMPLATE = '<html><body>Factuur {{ invoice_id }} voor {{ recipient_name }} ({{ month }}/{{ year }})</body></html>'


@pytest.fixture
def workspace(tmp_path):
    templates = tmp_path / 'templates'
    templates.mkdir()
    (templates / 'invoice.html').write_text(TEMPLATE, encoding='utf-8')
    members = tmp_path / 'leden.csv'
    members.write_text(MEMBERS_CSV, encoding='utf-8')
    config = tmp_path / 'config.yaml'
    config.write_text(CONFIG.format(templates=templates), encoding='utf-8')
    return tmp_path, config, members, templates


def _run(workspace, *extra_args):
    tmp_path, config, members, templates = workspace
    out = tmp_path / 'out'
    argv = ['-c', str(config), '--recipients', str(members), '--out', str(out), *extra_args]
    assert cli.main(argv) == 0
    return out


def test_dry_run_generates_pdf_named_after_invoice_id_and_log(workspace, monkeypatch):
    uploads = []
    monkeypatch.setattr(drive, 'upload', lambda local, remote: uploads.append((str(local), remote)))
    sent = []
    monkeypatch.setattr(cli, 'send_message', lambda smtp, message: sent.append(message))

    out = _run(workspace, '--dry-run', '--year', '2026', '--month', '5')

    pdf = out / 'AM20265-0.pdf'
    assert pdf.exists()
    assert pdf.read_bytes().startswith(b'%PDF')
    # inactive member Klaas is skipped
    assert not (out / 'AM20265-1.pdf').exists()
    # dry-run: nothing mailed, but PDFs still archived to Drive for inspection
    assert sent == []
    assert uploads == [(str(out), '/Ledenfacturen')]

    with open(out / 'invoice_log.csv', newline='', encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    assert rows == [{
        'invoice_id': 'AM20265-0', 'name': 'Piet Puk', 'email': 'piet@example.com',
        'year': '2026', 'month': '5', 'status': 'dry-run',
    }]


def test_send_sends_only_to_active_members_and_archives(workspace, monkeypatch):
    sent = []
    monkeypatch.setattr(cli, 'send_message', lambda smtp, message: sent.append(message))
    uploads = []
    monkeypatch.setattr(drive, 'upload', lambda local, remote: uploads.append((str(local), remote)))

    out = _run(workspace, '--year', '2026', '--month', '5')

    assert len(sent) == 1
    assert sent[0]['To'] == 'Piet Puk <piet@example.com>'
    assert sent[0]['Subject'] == 'Contributie 2026-5'
    attachment = next(p for p in sent[0].get_payload() if p.get_content_type() == 'application/pdf')
    assert attachment.get_filename() == 'AM20265-0.pdf'

    assert uploads == [(str(out), '/Ledenfacturen')]

    with open(out / 'invoice_log.csv', newline='', encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    assert rows[0]['status'] == 'sent'


def test_recipients_fetched_from_drive_when_no_local_file(workspace, monkeypatch, tmp_path):
    _, config, members, _ = workspace
    monkeypatch.setattr(cli, 'send_message', lambda smtp, message: None)
    monkeypatch.setattr(drive, 'upload', lambda local, remote: None)
    monkeypatch.setenv('WORK_DIR', str(tmp_path / 'work'))

    def fake_download(remote_path, local_dir):
        assert remote_path == "/Ledenadministratie.ods"
        local_dir.mkdir(parents=True, exist_ok=True)
        target = local_dir / "Ledenadministratie.ods"
        from unit.test_recipients import _write_ods
        _write_ods(target, MEMBERS_ROWS)
        return target

    monkeypatch.setattr(drive, 'download', fake_download)
    monkeypatch.delenv('RECIPIENTS_FILE', raising=False)

    out = tmp_path / 'out'
    assert cli.main(['-c', str(config), '--out', str(out), '--dry-run', '--year', '2026', '--month', '5']) == 0
    assert (out / 'AM20265-0.pdf').exists()


def test_recipients_file_env_var_is_used(workspace, monkeypatch, tmp_path):
    _, config, members, _ = workspace
    monkeypatch.setattr(cli, 'send_message', lambda smtp, message: None)
    monkeypatch.setattr(drive, 'upload', lambda local, remote: None)
    monkeypatch.setenv('RECIPIENTS_FILE', str(members))

    out = tmp_path / 'out'
    assert cli.main(['-c', str(config), '--out', str(out), '--dry-run', '--year', '2026', '--month', '5']) == 0
    assert (out / 'AM20265-0.pdf').exists()


def test_dry_run_env_var(workspace, monkeypatch):
    monkeypatch.setenv('DRY_RUN', '1')
    sent = []
    monkeypatch.setattr(cli, 'send_message', lambda smtp, message: sent.append(message))
    monkeypatch.setattr(drive, 'upload', lambda local, remote: None)

    _run(workspace, '--year', '2026', '--month', '5')

    assert sent == []


def test_resolve_period_defaults_to_next_month():
    # the workflow runs on the 23rd and invoices the FOLLOWING month
    now = datetime.datetime(2026, 4, 23)
    assert cli.resolve_period(now, {}, None, None) == (2026, 5)


def test_resolve_period_default_rolls_over_in_december():
    now = datetime.datetime(2026, 12, 23)
    assert cli.resolve_period(now, {}, None, None) == (2027, 1)


def test_resolve_period_wraps_explicit_month_past_december():
    now = datetime.datetime(2026, 12, 15)
    assert cli.resolve_period(now, {}, None, 13) == (2027, 1)


def test_resolve_period_rolls_months_beyond_24():
    now = datetime.datetime(2026, 4, 28)
    assert cli.resolve_period(now, {}, None, 24) == (2027, 12)
    assert cli.resolve_period(now, {}, None, 25) == (2028, 1)


def test_resolve_period_rolls_month_zero_and_negative_backwards():
    now = datetime.datetime(2026, 4, 28)
    assert cli.resolve_period(now, {}, None, 0) == (2025, 12)
    assert cli.resolve_period(now, {}, None, -3) == (2025, 9)


def test_resolve_period_accepts_string_values_from_yaml_config():
    now = datetime.datetime(2026, 4, 28)
    assert cli.resolve_period(now, {'invoice': {'year': '2026', 'month': '13'}}, None, None) == (2027, 1)
    assert cli.resolve_period(now, {'invoice': {'month': '5'}}, None, None) == (2026, 5)


def test_resolve_period_partial_config_falls_back_per_field():
    now = datetime.datetime(2026, 4, 28)
    # only a year configured: month falls back to the current month
    assert cli.resolve_period(now, {'invoice': {'year': 2030}}, None, None) == (2030, 4)
    # only a month configured: year falls back to the current year
    assert cli.resolve_period(now, {'invoice': {'month': 11}}, None, None) == (2026, 11)


def test_member_filter_by_email(workspace, monkeypatch):
    monkeypatch.setattr(cli, 'send_message', lambda smtp, message: None)
    monkeypatch.setattr(drive, 'upload', lambda local, remote: None)

    out = _run(workspace, '--dry-run', '--year', '2026', '--month', '5', '--member', 'PIET@example.com')

    assert (out / 'AM20265-0.pdf').exists()
    assert not (out / 'AM20265-1.pdf').exists()


def test_member_filter_can_target_inactive_member_by_name(workspace, monkeypatch):
    # Klaas is marked inactive in the fixture; an explicit selection still invoices him
    monkeypatch.setattr(cli, 'send_message', lambda smtp, message: None)
    monkeypatch.setattr(drive, 'upload', lambda local, remote: None)

    out = _run(workspace, '--dry-run', '--year', '2026', '--month', '5', '--member', 'klaas klaassen')

    assert (out / 'AM20265-0.pdf').exists()
    with open(out / 'invoice_log.csv', newline='', encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    assert rows[0]['email'] == 'klaas@example.com'


def test_member_env_var(workspace, monkeypatch):
    monkeypatch.setenv('MEMBER', 'piet@example.com')
    monkeypatch.setattr(cli, 'send_message', lambda smtp, message: None)
    monkeypatch.setattr(drive, 'upload', lambda local, remote: None)

    out = _run(workspace, '--dry-run', '--year', '2026', '--month', '5')

    assert (out / 'AM20265-0.pdf').exists()
    assert not (out / 'AM20265-1.pdf').exists()


def test_unknown_member_returns_error(workspace, monkeypatch, tmp_path):
    _, config, members, _ = workspace
    monkeypatch.setattr(drive, 'upload', lambda local, remote: None)

    out = tmp_path / 'out'
    rc = cli.main(['-c', str(config), '--recipients', str(members), '--out', str(out),
                   '--dry-run', '--year', '2026', '--month', '5', '--member', 'nobody'])

    assert rc == 1
    assert not list(out.glob('*.pdf'))


def test_resolve_template_uses_local_then_drive_fallback(workspace, monkeypatch, tmp_path):
    import argparse

    from invoice_automation.config import load_config

    _, config_path, _, templates = workspace
    config = load_config(str(config_path))
    args = argparse.Namespace(templates=None)

    # local template exists -> used directly
    assert cli._resolve_template(args, config) == templates / 'invoice.html'

    # explicit --templates dir wins
    args2 = argparse.Namespace(templates=str(tmp_path / 'other'))
    assert cli._resolve_template(args2, config) == tmp_path / 'other' / 'invoice.html'

    # no local template -> fetched from the configured Drive path
    (templates / 'invoice.html').unlink()
    config['templates_dir'] = str(templates)
    fetched = {}
    def fake_download(remote_path, local_dir):
        fetched['remote'] = remote_path
        local_dir.mkdir(parents=True, exist_ok=True)
        return local_dir / 'factuurtemplate.odt'
    monkeypatch.setattr(drive, 'download', fake_download)
    monkeypatch.setenv('WORK_DIR', str(tmp_path / 'work'))

    path = cli._resolve_template(args, config)
    assert fetched['remote'] == '/factuurtemplate.odt'
    assert path == tmp_path / 'work' / 'factuurtemplate.odt'


def test_resolve_period_config_overrides_system_time_and_args_win():
    now = datetime.datetime(2026, 4, 28)
    assert cli.resolve_period(now, {'invoice': {'year': 2026, 'month': 5}}, None, None) == (2026, 5)
    assert cli.resolve_period(now, {'invoice': {'year': 2026, 'month': 5}}, 2030, 11) == (2030, 11)


def test_make_invoice_id():
    assert cli.make_invoice_id('AM', 2026, 5, 3) == 'AM20265-3'
