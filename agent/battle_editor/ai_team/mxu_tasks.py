"""Load the local Project Interface for the workshop and native job compiler."""
import json
from ..storage import within

if __package__ and __package__.endswith(".battle_editor.ai_team"):
    from ...modules.jobs.catalog import (
        IMPORT_GUIDE, _LEVEL_TASK, _ALL_SERVANTS, _LEVEL_OPTIONS, _DEFAULTS, _NOTES, _SUMMON_TITLES,
        _task_warning, _invalid, _settings, _share, _default, _input_fields, _encode, CatalogRules
    )
else:
    from modules.jobs.catalog import (
        IMPORT_GUIDE, _LEVEL_TASK, _ALL_SERVANTS, _LEVEL_OPTIONS, _DEFAULTS, _NOTES, _SUMMON_TITLES,
        _task_warning, _invalid, _settings, _share, _default, _input_fields, _encode, CatalogRules
    )


class TaskCatalog(CatalogRules):
    def __init__(self, root):
        assets = root if (root / "interface.json").is_file() else root / "assets"

        def read(filename):
            return json.loads(within(assets / filename, assets).read_text("utf-8-sig"))

        try:
            pi = read("interface.json")
            super().__init__(pi, map(read, pi.get("import", [])))
        except (OSError, ValueError, KeyError) as exc:
            raise _invalid("无法读取本地 MXU 任务目录，请检查 interface.json 及其导入文件。") from exc
