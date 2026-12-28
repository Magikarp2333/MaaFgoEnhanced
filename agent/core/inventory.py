"""Offline validation of inventory snapshots. No account selection, disk access or UI imports."""


def positive_id(value):
    if type(value) is int and value > 0:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal() and int(value) > 0:
        return int(value)
    return None


def bond_progress(row):
    level, limit = row.get('bond_level'), row.get('bond_limit')
    if type(level) is int and type(limit) is int and limit > 0 and 0 <= level <= limit:
        return level, limit
    return None


def inventory_rows(document, kind, *, region="", max_id_digits=None) -> dict[int, dict]:
    """Index one complete scan by positive ID, before any alias or gameplay filtering."""
    if (not isinstance(document, dict) or document.get("schema_version") != 1
            or document.get("kind") != kind or document.get("scan_complete") is not True):
        raise ValueError("需要完成扫描的schema v1本地库")
    if region and document.get("region") and document["region"] != region:
        raise ValueError("库存区服不匹配")
    rows = document.get(kind)
    if not isinstance(rows, list) or len(rows) > 10000:
        raise ValueError("对象数组无效")
    if type(document.get("count")) is not int or document["count"] != len(rows):
        raise ValueError("ID或count校验失败")
    indexed = {}
    for row in rows:
        raw = row.get("id") if isinstance(row, dict) else None
        if max_id_digits is not None and isinstance(raw, str) and len(raw) > max_id_digits:
            raise ValueError("ID或count校验失败")
        identity = positive_id(raw)
        if identity is None or identity in indexed:
            raise ValueError("ID或count校验失败")
        indexed[identity] = row
    return indexed


def inventory_document_status(document, kind):
    """Validate one inventory snapshot and return UI status and rows by ID."""
    indexed = inventory_rows(document, kind)
    rows = indexed.values()
    status = {'available':True, 'count':len(indexed), 'generatedAt':document.get('generated_at'),
              'catalogComplete':document.get('catalog_complete') is not False,
              'mlbKnown':all(row.get('limit_break_known') is True for row in rows) if kind == 'equips' else None}
    source = document.get('source')
    if source in ('capture', 'scan'):
        status['source'] = source
    if source == 'capture':
        if document.get('region') in ('CN', 'JP'):
            status['region'] = document['region']
        if isinstance(document.get('captured_at'), str):
            status['capturedAt'] = document['captured_at']
    if kind == 'servants':
        status['bondKnown'] = sum(bond_progress(row) is not None for row in rows)
    return status, indexed


def scan_ids(document, expected_kind, item_key) -> set[str]:
    """Legacy formation scans accept textual IDs and counts. Keep these distinct from numeric snapshots."""
    if not isinstance(document, dict):
        raise ValueError("顶层不是对象")
    if document.get("schema_version") != 1:
        raise ValueError("schema_version 不是 1")
    if document.get("kind") != expected_kind:
        raise ValueError(f"kind 不是 {expected_kind}")
    if document.get("scan_complete") is not True:
        raise ValueError("scan_complete 不是 true")
    items = document.get(item_key)
    if not isinstance(items, list):
        raise ValueError(f"缺少 {item_key} 数组")
    ids = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f"{item_key}[{index}] 不是对象")
        item_id = str(item.get("id") or "").strip()
        if not item_id:
            raise ValueError(f"{item_key}[{index}] 缺少 ID")
        ids.append(item_id)
    unique_ids = set(ids)
    if len(unique_ids) != len(ids):
        raise ValueError(f"{item_key} 包含重复 ID")
    try:
        declared_count = int(document.get("count"))
    except (TypeError, ValueError) as exc:
        raise ValueError("count 不是整数") from exc
    if declared_count != len(unique_ids):
        raise ValueError(f"count={declared_count} 与实际 {len(unique_ids)} 不一致")
    return unique_ids
