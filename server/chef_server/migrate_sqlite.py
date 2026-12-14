"""Однократный перенос старой базы ИИ-шефа. Активные cookie не переносятся."""
import sqlite3
from contextlib import closing
from pathlib import Path

from psycopg import sql

from .db import connect, init_db

TABLES = ("users", "chats", "selections", "conversations", "messages", "events",
          "diagnostics", "rag_changes", "rag_state")


def migrate(source: Path, database_url: str) -> dict[str, int]:
    uri = source.resolve(strict=True).as_uri() + "?mode=ro"
    counts = {}
    with closing(sqlite3.connect(uri, uri=True)) as old:
        old.execute("BEGIN")
        tables = {r[0] for r in old.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not set(TABLES[:7]).issubset(tables) or ("rag_changes" in tables) != ("rag_state" in tables):
            raise ValueError("Исходный файл не содержит полной схемы ИИ-шефа.")
        init_db(database_url)
        with connect(database_url) as pg, pg.transaction():
            targets = [sql.Identifier(name) for name in (*TABLES, "sessions", "meta")]
            pg.execute(sql.SQL("LOCK TABLE {} IN ACCESS EXCLUSIVE MODE").format(sql.SQL(", ").join(targets)))
            if pg.execute("SELECT 1 FROM meta WHERE key='sqlite_imported'").fetchone() or any(
                pg.execute(sql.SQL("SELECT 1 FROM {} LIMIT 1").format(table)).fetchone()
                for table in targets[:-1]
            ):
                raise ValueError("Для переноса нужна пустая база PostgreSQL. Данные не перезаписаны.")
            for name in TABLES:
                if name not in tables:  # в схеме v1 ещё нет редактора каталога
                    continue
                rows = old.execute(f'SELECT * FROM "{name}"')
                columns = sql.SQL(", ").join(sql.Identifier(col[0]) for col in rows.description)
                table = sql.Identifier(name)
                statement = sql.SQL("COPY {} ({}) FROM STDIN").format(table, columns)
                count = 0
                with pg.cursor().copy(statement) as writer:
                    for row in rows:
                        writer.write_row(row)
                        count += 1
                actual = pg.execute(sql.SQL("SELECT count(*) AS n FROM {}").format(table)).fetchone()["n"]
                if actual != count:
                    raise ValueError(f"Количество строк в {name} не совпало.")
                counts[name] = count
            for name, column in (("messages", "seq"), ("events", "id")):
                table, key = sql.Identifier(name), sql.Identifier(column)
                next_id = pg.execute(sql.SQL("SELECT COALESCE(MAX({}), 0) + 1 AS n FROM {}")
                                     .format(key, table)).fetchone()["n"]
                pg.execute(sql.SQL("ALTER TABLE {} ALTER COLUMN {} RESTART WITH {}")
                           .format(table, key, sql.Literal(next_id)))
            pg.execute("INSERT INTO meta(key, value) VALUES ('sqlite_imported', 'yes')")
    return counts
