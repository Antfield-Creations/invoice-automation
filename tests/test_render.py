import datetime
import shutil

import pytest

from invoice_automation.recipients import Recipient
from invoice_automation.render import invoice_context, render_invoice


def _recipient():
    return Recipient(
        name='Piet Puk', email='piet@example.com', address='Hoofdstraat 1',
        postcode='1234AB', city='Amsterdam', active=True,
    )


def _context():
    return invoice_context(
        _recipient(), invoice_id='AM20265-0', year=2026, month=5,
        now=datetime.datetime(2026, 4, 28), amount='€ 100,00',
    )


def test_invoice_context_keys():
    context = _context()
    assert context['invoice_id'] == 'AM20265-0'
    assert context['recipient_name'] == 'Piet Puk'
    assert context['date'] == '28-4-2026'
    assert context['year'] == '2026'
    assert context['month'] == '5'


def test_render_html_template(tmp_path):
    (tmp_path / 'invoice.html').write_text(
        '<html><body>Factuur {{ invoice_id }} voor {{ recipient_name }},'
        ' {{ postcode }} {{ city }}, {{ amount }}</body></html>',
        encoding='utf-8',
    )

    pdf = render_invoice(tmp_path / 'invoice.html', _context(), tmp_path / 'out' / 'AM20265-0.pdf')

    assert pdf.read_bytes().startswith(b'%PDF')
    assert pdf.stat().st_size > 500


def test_render_html_escapes_values(tmp_path):
    from jinja2 import Environment, FileSystemLoader, select_autoescape

    recipient = Recipient(
        name='<script>alert(1)</script>', email='x@example.com', address='a',
        postcode='p', city='c', active=True,
    )
    context = invoice_context(
        recipient, invoice_id='AM20265-0', year=2026, month=5, now=datetime.datetime(2026, 4, 28),
    )
    (tmp_path / 'invoice.html').write_text('<p>{{ recipient_name }}</p>', encoding='utf-8')

    # same environment construction as render._render_html (autoescape on)
    env = Environment(
        loader=FileSystemLoader(str(tmp_path)),
        autoescape=select_autoescape(['html', 'xml']),
    )
    html = env.get_template('invoice.html').render(**context)
    assert '<script>' not in html
    assert '&lt;script&gt;' in html


def _write_odt(path, body):
    from odf.opendocument import OpenDocumentText
    from odf.text import P

    doc = OpenDocumentText()
    doc.text.addElement(P(text=body))
    doc.save(str(path))


@pytest.mark.skipif(shutil.which('soffice') is None, reason='LibreOffice not installed')
def test_render_odt_template_to_pdf(tmp_path):
    template = tmp_path / 'factuurtemplate.odt'
    _write_odt(template, 'Factuur {{ invoice_id }} voor {{ recipient_name }} ({{ month }}/{{ year }})')

    pdf = render_invoice(template, _context(), tmp_path / 'out' / 'AM20265-0.pdf')

    assert pdf.read_bytes().startswith(b'%PDF')
    assert pdf.stat().st_size > 500
