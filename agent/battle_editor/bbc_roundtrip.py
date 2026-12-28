"""Re-import BBC edits through the same offline converter before returning a configuration."""
from .bbc_import import import_bbc_document
from .storage import encode_json
if __package__ and __package__.endswith(".battle_editor"):
    from ..modules.bbc import conversion
else:
    from modules.bbc import conversion


def export_bbc_source(root, data, original):
    return conversion.verified_export(
        data, original, validate=encode_json,
        convert=lambda config, name: import_bbc_document(root, config, name),
    )
