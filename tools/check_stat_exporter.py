"""Check the public exporter contract without importing upstream code or opening account files."""
import argparse
import ast
from pathlib import Path
import sys
from urllib.request import urlopen


REPO = "ayamedog/fgo-stat-exporter"
UPSTREAM = "src/fgo_local_exporter/statistics.py"
ADAPTER = Path(__file__).resolve().parents[1] / "agent/battle_editor/stat_fields.py"


def fields(source, table_name, selected=None):
    """Accept only literal field lists and named string constants. Fail closed on layout changes."""
    values = {}
    for statement in ast.parse(source).body:
        if not isinstance(statement, ast.Assign) or not isinstance(statement.targets[0], ast.Name):
            continue
        key = statement.targets[0].id
        values[key] = statement.value
        if key != table_name:
            continue
        if not isinstance(statement.value, ast.Dict):
            break
        result = {}
        for name, value in zip(statement.value.keys, statement.value.values):
            table = ast.literal_eval(name)
            if selected is not None and table not in selected:
                continue
            if isinstance(value, ast.Name):
                value = values[value.id]
            result[table] = set(ast.literal_eval(value).split())
        return result
    raise ValueError(f"无法静态读取 {table_name}，请复核字段声明结构。")


def compare(source):
    needed = fields(ADAPTER.read_bytes(), "TABLES")
    provided = fields(source, "_FIELDS", needed)
    return {table: sorted(names - provided.get(table, set())) for table, names in needed.items()
            if not names <= provided.get(table, set())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--ref", default="HEAD", help="GitHub 分支、标签或提交，默认跟踪上游默认分支")
    group.add_argument("--source", type=Path, help="本地上游源码根目录，离线检查")
    args = parser.parse_args()
    try:
        if args.source:
            source = (args.source / UPSTREAM).read_bytes()
        else:
            url = f"https://raw.githubusercontent.com/{REPO}/{args.ref}/{UPSTREAM}"
            with urlopen(url, timeout=20) as response:
                source = response.read(1024 * 1024)
        missing = compare(source)
    except (OSError, SyntaxError, ValueError, TypeError, KeyError, AttributeError) as error:
        print(f"未完成上游检查，{error}", file=sys.stderr)
        return 2
    for table, names in missing.items():
        print(f"{table} 缺少字段 {', '.join(names)}")
    if missing:
        return 1
    print(f"{REPO} ({args.source or args.ref}) 所用字段均存在。请另跑导入测试确认语义。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
