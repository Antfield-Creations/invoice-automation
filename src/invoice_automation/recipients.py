import csv
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence

# Column headers as exported from the members spreadsheet (Proton Sheets -> ODS/CSV)
COLUMN_NAME = 'Naam'
COLUMN_EMAIL = 'E-mailadres'
COLUMN_ADDRESS = 'Adres'
COLUMN_POSTCODE = 'Postcode'
COLUMN_CITY = 'Woonplaats'
COLUMN_ACTIVE = 'Actief'

DEFAULT_ACTIVE_VALUES = ['Ja', 'ja', 'Actief lid']


@dataclass
class Recipient:
    name: str
    email: str
    address: str
    postcode: str
    city: str
    active: bool


def _find_column(header: List[str], name: str) -> int:
    """Exact header match first, then prefix (e.g. 'Actief (vink deze optie aan ...)')."""
    for i, h in enumerate(header):
        if h == name:
            return i
    for i, h in enumerate(header):
        if h.startswith(name):
            return i
    return -1


def _rows_from_csv(path: Path) -> List[List[str]]:
    # utf-8-sig strips the BOM that spreadsheet exports often carry
    with open(path, newline='', encoding='utf-8-sig') as f:
        return [row for row in csv.reader(f)]


def _rows_from_ods(path: Path) -> List[List[str]]:
    from odf import teletype
    from odf.opendocument import load
    from odf.table import Table, TableCell, TableRow

    doc = load(str(path))
    rows: List[List[str]] = []
    for table in doc.spreadsheet.getElementsByType(Table):
        for row in table.getElementsByType(TableRow):
            rows.append([teletype.extractText(c) for c in row.getElementsByType(TableCell)])
        break  # first sheet only
    return rows


def load_recipients(path: str | Path, active_values: Optional[Sequence[str]] = None) -> List[Recipient]:
    """Read the members file downloaded from Proton Drive (.ods or .csv)."""
    if active_values is None:
        active_values = DEFAULT_ACTIVE_VALUES

    path = Path(path)
    rows = _rows_from_ods(path) if path.suffix.lower() == '.ods' else _rows_from_csv(path)
    rows = [row for row in rows if any(cell.strip() for cell in row)]
    if not rows:
        return []

    header = [h.strip() for h in rows[0]]
    columns = {key: _find_column(header, col) for key, col in {
        'name': COLUMN_NAME,
        'email': COLUMN_EMAIL,
        'address': COLUMN_ADDRESS,
        'postcode': COLUMN_POSTCODE,
        'city': COLUMN_CITY,
        'active': COLUMN_ACTIVE,
    }.items()}

    def cell(row: List[str], key: str) -> str:
        i = columns[key]
        return row[i].strip() if 0 <= i < len(row) else ''

    return [
        Recipient(
            name=cell(row, 'name'),
            email=cell(row, 'email'),
            address=cell(row, 'address'),
            postcode=cell(row, 'postcode'),
            city=cell(row, 'city'),
            active=cell(row, 'active') in active_values,
        )
        for row in rows[1:]
    ]
