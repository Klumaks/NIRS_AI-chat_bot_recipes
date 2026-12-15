"""Явный запуск на полном корпусе в изолированной схеме PostgreSQL. Нужен psutil."""
import hashlib
import json
import os
import platform
import threading
import time
from pathlib import Path
from statistics import median

import psutil

from chef_server.app import create_app
from conftest import Api, SEARCH_DIR, make_service
from rag.corpus import load_corpus
from rag.search import RecipeSearcher


def test_catalog_writes(settings, make_admin, monkeypatch):
    path = Path(os.getenv("CHEF_BENCH_CORPUS", SEARCH_DIR / "data/corpus.jsonl"))
    versions = json.loads((SEARCH_DIR / "benchmark/kt2/versions.json").read_text(encoding="utf-8"))
    with path.open("rb") as f:
        assert hashlib.file_digest(f, "sha256").hexdigest() == versions["corpus.jsonl"]
    corpus = load_corpus(path)
    assert len(corpus) == 153848
    start = time.perf_counter()
    searcher = RecipeSearcher.build(corpus, "lemma")
    initial = time.perf_counter() - start
    assert searcher.mode == "lemma"
    service = make_service(searcher, settings.database_url, "corpus")
    cat = service.cat
    api = Api(create_app(settings, search=service))
    original = cat._build
    builds = []

    def timed_build(history):
        start = time.perf_counter()
        result = original(history)
        builds.append(time.perf_counter() - start)
        return result

    monkeypatch.setattr(cat, "_build", timed_build)
    process = psutil.Process()
    results = []

    def rss():
        return round(process.memory_info().rss / 2**20, 1)

    def measure(op, action, status):
        before = rss()
        samples = [before]
        stop = threading.Event()

        def sample():
            while not stop.wait(0.02):
                samples.append(rss())

        worker = threading.Thread(target=sample)
        worker.start()
        builds.clear()
        try:
            t = time.perf_counter()
            response = action()
            elapsed = time.perf_counter() - t
        finally:
            stop.set()
            worker.join()
        assert response.status_code == status, response.text
        assert len(builds) == 1
        after = rss()
        row = dict(op=op, build_s=round(builds[0], 3), request_s=round(elapsed, 3),
                   before_mib=before, peak_mib=max(*samples, after), after_mib=after)
        results.append(row)
        print(row, flush=True)
        return response.json()

    try:
        email, password = make_admin()
        assert api.post("/auth/login", {"email": email, "password": password}).status_code == 200
        print(platform.platform(), platform.python_version(), "initial_s", round(initial, 3))
        recipe = {"title": "Проверка каталога", "url": "https://example.org/recipe",
                  "ingredients": [{"name": "Яйцо куриное"}, {"name": "Молоко"}]}
        endpoint = "/admin/rag/recipes"
        for _ in range(5):
            added = measure("add", lambda: api.post(endpoint, recipe), 201)
            rid = added["recipe_id"]
            assert rid in cat.search_ids("молоко")[0] and rid not in cat.search_ids("курица")[0]
            url = "/api/v1" + endpoint + "/" + str(rid)
            headers = {"Origin": "http://localhost:5173"}
            edit = dict(recipe, expected_version=added["corpus_version"],
                        ingredients=[{"name": "Яйцо"}, {"name": "Курица"}])
            updated = measure("edit", lambda: api.c.put(url, json=edit, headers=headers), 200)
            assert rid in cat.search_ids("курица")[0] and rid not in cat.search_ids("молоко")[0]
            measure("delete", lambda: api.c.request("DELETE", url, headers=headers,
                    json={"expected_version": updated["corpus_version"]}), 200)
            assert rid not in cat.search_ids("курица")[0] and cat.live_count == len(corpus)
        for op in ("add", "edit", "delete"):
            rows = [r for r in results if r["op"] == op]
            for field in ("build_s", "request_s", "peak_mib"):
                values = [r[field] for r in rows]
                print(op, field, "median", median(values), "max", max(values))
    finally:
        api.close()
