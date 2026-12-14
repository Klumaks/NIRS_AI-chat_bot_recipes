"""Явный запуск с настоящей моделью: python -m pytest -qs tests/live_latency.py"""
import secrets
import time
import uuid
from pathlib import Path

from chef_server.app import create_app
from chef_server.config import Settings
from conftest import Api

# Каждый блок — новый подбор и диалог. Ноль означает отсутствие ответа в источнике.
CASES = [
    ("огурцы, йогурт, укроп, чеснок, лимон, горчица", 153848, [
        ("На сколько минут оставить огурцы с солью?", 2),
        ("Как долго прогревать семена горчицы?", 1),
        ("При какой температуре запекать в духовке по рецепту?", 0)]),
    ("курица, рис, лук", 147969, [
        ("Сколько времени мариновать курицу?", 1),
        ("При какой температуре и как долго запекать?", 6),
        ("Можно ли заменить рис киноа согласно рецепту?", 0)]),
    ("гречка, шампиньоны, лук", 129518, [
        ("Как долго варить гречку в микроволновке?", 1),
        ("На каком масле жарить лук и шампиньоны?", 2),
        ("Как приготовить борщ?", 0)]),
    ("фарш, картошка", 3104, [
        ("Как долго запекать под грилем в МВ?", 5),
        ("Какую температуру духовки указывает автор?", 0)]),
    ("сырники, творог, мука", 10227, [
        ("Какой ложкой выкладывать тесто?", 2),
        ("На каком огне жарить сырники?", 4)]),
    ("огурец, йогурт, укроп, лимонный сок, чеснок, оливковое масло, белый перец", 153849, [
        ("На сколько оставить огурцы после засолки?", 1),
        ("Сколько градусов должна быть температура холодильника по рецепту?", 0)]),
]


def test_full_catalog_latency(settings, make_admin):
    """Проверяет время, статус, URL и шаги. Смысл текста оценивается отдельно."""
    config = Settings.from_env()
    config.database_url = settings.database_url  # временная схема из conftest
    config.corpus_path = config.search_dir / "data" / "corpus.jsonl"
    assert config.corpus_path.exists(), "Сначала выполните python prepare_corpus.py"
    config.cookie_secure = False
    config.allowed_origins = settings.allowed_origins
    email, password = make_admin(password=secrets.token_urlsafe(24))
    api = Api(create_app(config))
    times, failed = [], []
    try:
        assert api.post("/auth/login", {"email": email, "password": password}).status_code == 200
        demo = Path(__file__).resolve().parents[1] / "demo" / "recipes.jsonl"
        assert api.post("/admin/rag/import", {"text": demo.read_text(encoding="utf-8")}).status_code == 201
        assert api.get("/health").json()["search"]["catalog"]["records"] == 153850
        for products, rid, questions in CASES:
            sel = api.post("/selections", {"products_text": products}).json()
            recipe = api.post(f"/selections/{sel['selection_id']}/recipe", {"recipe_id": rid}).json()
            for question, step in questions:
                body = {"message_id": uuid.uuid4().hex, "text": question}
                start = time.perf_counter()
                result = api.post(f"/conversations/{recipe['conversation_id']}/messages", body).json()
                seconds = time.perf_counter() - start
                times.append(seconds)
                sources = result.get("sources", [])
                if step:
                    ok = result.get("status") == "answered" and any(
                        s["recipe_id"] == rid and s["url"] == recipe["url"] and step in s["step_numbers"]
                        for s in sources)
                else:
                    ok = result.get("status") == "insufficient_context" and not sources
                print(f"{len(times):02} {seconds:.3f} с", question, result.get("answer", result.get("error")))
                if not ok or not result.get("answer") or seconds > 4:
                    failed.append(len(times))
    finally:
        api.close()
    print(f"{config.llm_model}, среднее {sum(times)/len(times):.3f} с, максимум {max(times):.3f} с")
    assert not failed, failed
