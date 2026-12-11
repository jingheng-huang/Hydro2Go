"""Model identity of mother_template/sphymodel/utilities/model_identity.py for the preprocessing."""
import importlib.util
from pathlib import Path

_path = Path(__file__).resolve().parents[2] / 'mother_template/sphymodel/utilities/model_identity.py'
_spec = importlib.util.spec_from_file_location('hydro_model_identity', _path)
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
IDENTITY_FILE = _module.IDENTITY_FILE
model_identity = _module.model_identity
write_identity = _module.write_identity
changed_parts = _module.changed_parts
archive_if_model_changed = _module.archive_if_model_changed
assert_current_model = _module.assert_current_model
