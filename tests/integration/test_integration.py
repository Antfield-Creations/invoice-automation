"""End-to-end integration test: full invoice pipeline in dry-run mode.

Unlike tests/test_cli.py (which calls cli.main() in-process with mocked
drive/send_message boundaries), this test runs src/main.py as a subprocess
with real files on disk. It exercises the full local pipeline:

    config.yaml -> recipients CSV -> Jinja2 HTML render -> WeasyPrint PDF
    -> invoice_log.csv

Dry-run mode (+ no drive config section) means no SMTP connection is attempted
and nothing is archived to Proton Drive. This is the canary for refactors:
if the pipeline breaks, this test breaks.
"""
import csv
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent

CONFIG = """\
sender:
  name: Atelier Miereveld
  email: ateliermiereveld@proton.me
invoice:
  id_prefix: AM
  template: invoice.html
  amount: "EUR 25,00"
templates_dir: {templates}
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

TEMPLATE = (
    '<html><body>'
    '<h1>Factuur {{ invoice_id }}</h1>'
    '<p>Voor {{ recipient_name }}, {{ address }}, {{ postcode }} {{ city }}</p>'
    '<p>Periode {{ month }}/{{ year }} — {{ amount }}</p>'
    '</body></html>'
)


def _setup_workspace(tmp_path: Path) -> dict:
    """Create config, recipients CSV, and HTML template in tmp_path."""
    templates = tmp_path / 'templates'
    templates.mkdir()
    (templates / 'invoice.html').write_text(TEMPLATE, encoding='utf-8')

    members = tmp_path / 'leden.csv'
    members.write_text(MEMBERS_CSV, encoding='utf-8')

    config = tmp_path / 'config.yaml'
    config.write_text(CONFIG.format(templates=templates), encoding='utf-8')

    return {'config': config, 'members': members, 'templates': templates}


def test_dry_run_full_pipeline(tmp_path):
    """Run src/main.py as a subprocess: full pipeline, dry-run, no archive."""
    ws = _setup_workspace(tmp_path)
    out = tmp_path / 'out'

    result = subprocess.run(
        [
            sys.executable, str(REPO_ROOT / 'src' / 'main.py'),
            '-c', str(ws['config']),
            '--recipients', str(ws['members']),
            '--out', str(out),
            '--dry-run',
            '--no-archive',
            '--year', '2026',
            '--month', '5',
        ],
        capture_output=True, text=True, cwd=REPO_ROOT,
    )

    assert result.returncode == 0, f'stderr: {result.stderr}'

    # PDF generated for the active member only (Klaas is inactive)
    pdf = out / 'AM20265-0.pdf'
    assert pdf.exists(), f'expected {pdf}; stdout: {result.stdout}'
    assert pdf.read_bytes().startswith(b'%PDF')
    assert pdf.stat().st_size > 500
    assert not (out / 'AM20265-1.pdf').exists()

    # Log written with correct status
    log = out / 'invoice_log.csv'
    assert log.exists()
    with open(log, newline='', encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 1
    assert rows[0]['invoice_id'] == 'AM20265-0'
    assert rows[0]['name'] == 'Piet Puk'
    assert rows[0]['email'] == 'piet@example.com'
    assert rows[0]['status'] == 'dry-run'

    # stdout confirms what happened
    assert 'dry-run' in result.stdout
    assert 'AM20265-0' in result.stdout


def test_dry_run_via_env_var(tmp_path):
    """DRY_RUN=1 env var produces the same result as --dry-run flag."""
    import os

    ws = _setup_workspace(tmp_path)
    out = tmp_path / 'out'

    env = {**os.environ, 'DRY_RUN': '1'}
    result = subprocess.run(
        [
            sys.executable, str(REPO_ROOT / 'src' / 'main.py'),
            '-c', str(ws['config']),
            '--recipients', str(ws['members']),
            '--out', str(out),
            '--no-archive',
            '--year', '2026',
            '--month', '5',
        ],
        capture_output=True, text=True, cwd=REPO_ROOT, env=env,
    )

    assert result.returncode == 0, f'stderr: {result.stderr}'
    assert (out / 'AM20265-0.pdf').exists()

    with open(out / 'invoice_log.csv', newline='', encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    assert rows[0]['status'] == 'dry-run'


def test_dry_run_member_filter(tmp_path):
    """--member flag filters to a single recipient in the subprocess pipeline."""
    ws = _setup_workspace(tmp_path)
    out = tmp_path / 'out'

    result = subprocess.run(
        [
            sys.executable, str(REPO_ROOT / 'src' / 'main.py'),
            '-c', str(ws['config']),
            '--recipients', str(ws['members']),
            '--out', str(out),
            '--dry-run',
            '--no-archive',
            '--year', '2026',
            '--month', '5',
            '--member', 'piet@example.com',
        ],
        capture_output=True, text=True, cwd=REPO_ROOT,
    )

    assert result.returncode == 0, f'stderr: {result.stderr}'
    assert (out / 'AM20265-0.pdf').exists()
    assert not (out / 'AM20265-1.pdf').exists()


def test_dry_run_unknown_member_exits_nonzero(tmp_path):
    """Unknown --member value exits with code 1 and generates no PDFs."""
    ws = _setup_workspace(tmp_path)
    out = tmp_path / 'out'

    result = subprocess.run(
        [
            sys.executable, str(REPO_ROOT / 'src' / 'main.py'),
            '-c', str(ws['config']),
            '--recipients', str(ws['members']),
            '--out', str(out),
            '--dry-run',
            '--no-archive',
            '--year', '2026',
            '--month', '5',
            '--member', 'nobody@example.com',
        ],
        capture_output=True, text=True, cwd=REPO_ROOT,
    )

    assert result.returncode == 1
    assert not list(out.glob('*.pdf'))
