"""Own glacier mass balance table of a job, checked with Basin_delineator/delineator/own_gmb.py."""
import importlib.util
from pathlib import Path

MAX_BYTES = 200 * 1024
_PARSER = None


def parser():
    global _PARSER
    if _PARSER is None:
        path = Path(__file__).resolve().parents[2] / 'Basin_delineator' / 'delineator' / 'own_gmb.py'
        spec = importlib.util.spec_from_file_location('hydro2go_own_gmb', path)
        _PARSER = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_PARSER)
    return _PARSER


def validate(content, gmb_window=None):
    """Parsed table; with gmb_window (start, end) at least one period must lie fully inside it."""
    if len(content.encode('utf-8')) > MAX_BYTES:
        raise ValueError(f'The glacier mass balance table exceeds {MAX_BYTES // 1024} KB.')
    table = parser().read_text(content)
    if gmb_window:
        start, end = gmb_window
        inside = [r for records in table.values() for r in records if r['start'] >= start and r['end'] <= end]
        if not inside:
            raise ValueError(f'No period of the glacier mass balance table lies inside the GMB years {start}-{end} '
                             '("2005-2010" ends in 2009; one year "2008" is 2008-2009).')
    return table


def inventory(content):
    """'rgi6' or 'rgi7': the inventory of the table's glacier ids."""
    return parser().table_inventory(parser().read_text(content))


def write(content, destination):
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content.lstrip('\ufeff'), encoding='utf-8')
    return destination
