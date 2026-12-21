import datetime
import os
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .recipients import Recipient


def invoice_context(
    recipient: Recipient,
    *,
    invoice_id: str,
    year: int,
    month: int,
    now: datetime.datetime,
    amount: str = '',
) -> Dict[str, Any]:
    """Placeholder context shared by the HTML and ODT templates ({{...}})."""
    return {
        'recipient_name': recipient.name,
        'address': recipient.address,
        'postcode': recipient.postcode,
        'city': recipient.city,
        'date': f'{now.day}-{now.month}-{year}',
        'year': str(year),
        'month': str(month),
        'invoice_id': invoice_id,
        'amount': amount,
    }


def render_invoice(template_path: str | Path, context: Dict[str, Any], out_pdf: str | Path) -> Path:
    """Render an invoice template (.odt via LibreOffice, .html via WeasyPrint) to PDF."""
    template_path = Path(template_path)
    out_pdf = Path(out_pdf)
    if template_path.suffix.lower() == '.odt':
        return _render_odt(template_path, context, out_pdf)
    return _render_html(template_path, context, out_pdf)


def _render_html(template_path: Path, context: Dict[str, Any], out_pdf: Path) -> Path:
    env = Environment(
        loader=FileSystemLoader(str(template_path.parent)),
        autoescape=select_autoescape(['html', 'xml']),
    )
    html = env.get_template(template_path.name).render(**context)
    # Imported lazily so ODT-only runs and CLI help do not need pango
    from weasyprint import HTML

    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    HTML(string=html).write_pdf(str(out_pdf))
    return out_pdf


def _fill_odt(template_path: Path, context: Dict[str, Any], out_path: Path) -> None:
    """Replace {{placeholder}} text in content.xml of the ODT template."""
    with zipfile.ZipFile(template_path) as zin:
        items = [(name, zin.read(name)) for name in zin.namelist()]
    with zipfile.ZipFile(out_path, 'w', zipfile.ZIP_DEFLATED) as zout:
        for name, data in items:
            if name == 'content.xml':
                text = data.decode('utf-8')
                for key, value in context.items():
                    text = text.replace('{{' + key + '}}', str(value))
                data = text.encode('utf-8')
            zout.writestr(name, data)


def _render_odt(template_path: Path, context: Dict[str, Any], out_pdf: Path) -> Path:
    # Drop LD_LIBRARY_PATH: IDE/runtime-bundled libstdc++ breaks LibreOffice
    env = dict(os.environ)
    env.pop('LD_LIBRARY_PATH', None)
    with tempfile.TemporaryDirectory() as tmp:
        filled = Path(tmp) / template_path.name
        _fill_odt(template_path, context, filled)
        subprocess.run(
            ['soffice', '--headless', '--convert-to', 'pdf', '--outdir', tmp, str(filled)],
            check=True, capture_output=True, text=True, timeout=180, env=env,
        )
        produced = Path(tmp) / (filled.stem + '.pdf')
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(produced, out_pdf)
    return out_pdf
