"""Перенос только добавленных рецептов с выборки на полный корпус той же версии."""
import json

from chef_server.config import Settings
from chef_server.db import connect
from chef_server.rag_input import recipe_key
from chef_server.search_adapter import SearchService


def promote(conn, catalog, sample_ids):
    source = f"{catalog.base_version}|sample_corpus|{len(sample_ids)}"
    target = catalog.base_key
    if source == target or not sample_ids < catalog.base_by_id.keys():
        raise ValueError("Нужен полный корпус той же версии.")
    with conn.transaction():
        conn.execute("LOCK TABLE rag_state, rag_changes IN EXCLUSIVE MODE")
        states = conn.execute("SELECT base_key, revision FROM rag_state").fetchall()
        if len(states) != 1 or states[0]["base_key"] != source:
            raise ValueError("Ожидались изменения только для выборки. Проверьте rag-status.")
        rows = conn.execute("SELECT base_key, recipe_id, op, record_json FROM rag_changes "
                            "ORDER BY recipe_id, revision").fetchall()
        keys = set()
        mapping = {}
        first = max(catalog.base_by_id) + 1
        for row in rows:
            old = row["recipe_id"]
            if (row["base_key"] != source or old in sample_ids or old in mapping or row["op"] != "upsert"):
                raise ValueError("Есть правки, удаления или другая версия. Необходим ручной перенос.")
            record = json.loads(row["record_json"])
            key = recipe_key(record)
            if key in keys or catalog.duplicate_of(record) is not None:
                raise ValueError(f"Дубликат рецепта {old}. Перенос отменён.")
            keys.add(key)
            mapping[old] = first + len(mapping)
        if not mapping:
            raise ValueError("Нет добавленных записей.")
        # У старых чатов собственные неизменяемые снимки. Их ID относятся к старой версии.
        revision = states[0]["revision"] + 1
        for old, new in mapping.items():
            conn.execute("UPDATE rag_changes SET base_key=%s, recipe_id=%s, revision=%s "
                         "WHERE base_key=%s AND recipe_id=%s", (target, new, revision, source, old))
        conn.execute("UPDATE rag_state SET base_key=%s, revision=%s, next_id=%s WHERE base_key=%s",
                     (target, revision, first + len(mapping), source))
    return mapping


if __name__ == "__main__":
    settings = Settings.from_env()
    data = settings.search_dir / "data"
    sample = [json.loads(line) for line in (data / "sample_corpus.jsonl").read_text(encoding="utf-8").splitlines()]
    search = SearchService(settings.search_dir, data / "corpus.jsonl", settings.search_mode, settings.database_url)
    cat = search.cat
    if len(cat.base_by_id) != cat.base.meta["records"] or any(cat.base_by_id.get(r["id"]) != r for r in sample):
        raise SystemExit("Выборка не соответствует полному корпусу.")
    with connect(settings.database_url) as db:
        print("Соответствие старых и новых ID", promote(db, cat, {r["id"] for r in sample}))
