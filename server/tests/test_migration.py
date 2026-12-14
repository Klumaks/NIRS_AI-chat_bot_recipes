import sqlite3
from contextlib import closing

import psycopg
import pytest

from chef_server.db import connect
from chef_server.migrate_sqlite import migrate


def test_health_on_pool_timeout(client_factory, monkeypatch):
    from psycopg_pool import ConnectionPool, PoolTimeout

    api = client_factory()

    def unavailable(self):
        raise PoolTimeout("private connection details")

    monkeypatch.setattr(ConnectionPool, "connection", unavailable)
    r = api.get("/health")
    assert r.status_code == 503 and r.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
    assert "private connection" not in r.text


def legacy(path):
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE users(user_id, email, password_hash, role, created_at);
            INSERT INTO users VALUES ('u', 'user@test.ru', 'hash', 'user', 't');
            CREATE TABLE sessions(token_hash);
            INSERT INTO sessions VALUES ('old');
            CREATE TABLE chats(chat_id, user_id, title, products_text, created_at, updated_at);
            INSERT INTO chats VALUES ('c', 'u', 'Рис', 'Рис', 't', 't');
            CREATE TABLE selections(selection_id, chat_id, filters_json, items_json, total,
                                    request_id, created_at, updated_at, candidates);
            INSERT INTO selections VALUES ('s','c','{}','[]',0,'r','t','t',x'00FF');
            CREATE TABLE conversations(conversation_id);
            CREATE TABLE messages(seq, message_id, chat_id, role, text, created_at);
            INSERT INTO messages VALUES (73, 'm', 'c', 'user', 'Привет', 't');
            CREATE TABLE events(id, occurred_at, event_type, status, request_id);
            INSERT INTO events VALUES (32, 't', 'login', 'ok', 'r');
            CREATE TABLE diagnostics(request_id);
        """)


def test_sqlite_import_keeps_ids_and_rejects_repeated_import(tmp_path, settings):
    source = tmp_path / "legacy.sqlite3"
    legacy(source)
    original = source.read_bytes()
    assert migrate(source, settings.database_url)["messages"] == 1
    with pytest.raises(ValueError, match="пустая"):
        migrate(source, settings.database_url)
    assert source.read_bytes() == original
    with connect(settings.database_url) as conn:
        assert not conn.execute("SELECT * FROM sessions").fetchall()
        assert conn.execute("SELECT candidates FROM selections").fetchone()["candidates"] == b"\x00\xff"
        assert conn.execute("SELECT text FROM messages").fetchone()["text"] == "Привет"
        assert conn.execute("INSERT INTO messages(message_id,chat_id,role,text,created_at) "
                            "VALUES ('m2','c','user','test','t') RETURNING seq").fetchone()["seq"] == 74
        assert conn.execute("INSERT INTO events(occurred_at,event_type,status,request_id) "
                            "VALUES ('t','login','ok','r2') RETURNING id").fetchone()["id"] == 33


def test_sqlite_import_rolls_back_all_tables(tmp_path, settings):
    source = tmp_path / "broken.sqlite3"
    legacy(source)
    with closing(sqlite3.connect(source)) as db:
        db.executescript("UPDATE messages SET chat_id='missing'")
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        migrate(source, settings.database_url)
    with connect(settings.database_url) as conn:
        assert not conn.execute("SELECT * FROM users").fetchall()
        assert not conn.execute("SELECT * FROM chats").fetchall()
