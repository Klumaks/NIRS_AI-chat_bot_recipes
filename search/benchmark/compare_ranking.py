"""Сравнение с КТ2 на одних и тех же карточках, запросах и метках."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
from statistics import mean

from benchmark.evaluate import recall_at_k, reciprocal_rank
from rag.bm25 import BM25Index
from rag.corpus import load_corpus, doc_text
from rag.search import RecipeSearcher
from rag.text import get_normalizer

HERE = Path(__file__).resolve().parent
KT = HERE / "kt2"
METRICS = ["Recall@3", "Recall@5", "Recall@10", "Recall@20", "MRR@100"]


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def compare(corpus_path, output):
    manifest = read(KT / "versions.json")
    with corpus_path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != manifest["corpus.jsonl"]:
            raise ValueError("Нужна версия корпуса КТ2")
    corpus = load_corpus(corpus_path)
    norm = get_normalizer("lemma")
    if norm.mode != "lemma":
        raise RuntimeError("Установите pymorphy3")
    index = BM25Index().build(norm.tokens(doc_text(r)) for r in corpus)
    queries = read(HERE / "queries.json")["queries"]
    with (HERE / "pool.csv").open(encoding="utf-8-sig") as f:
        pool = {(r["query_id"], int(r["recipe_id"])) for r in csv.DictReader(f, delimiter=";")}
    with (KT / "full_results.csv").open(encoding="utf-8-sig") as f:
        old = {r["query"]: list(map(int, r["top100"].split())) for r in csv.DictReader(f)
               if (r["mode"], r["rank"], float(r["k1"]), float(r["b"])) == ("lemma", "coverage", 1.5, 0.75)}
    if len(queries) != 30 or len(old) != 30 or len(pool) != 1048:
        raise ValueError("Неполный набор КТ2")
    results = []
    summary = {}
    for label, enhanced in [("before", False), ("after", True)]:
        engine = RecipeSearcher(corpus, index, "lemma", enhanced=enhanced)
        block = []
        for q in queries:
            key = q["id"]
            rel = set(q["relevant"])
            ranked = [h["id"] for h in engine.search(q["query"], 100)]
            if not enhanced and ranked != old[key]:
                raise ValueError(f"{key}: исходная выдача расходится с КТ2")
            row = dict(query=key, text=q["query"], version=label)
            for k in (3, 5, 10, 20):
                row[f"Recall@{k}"] = recall_at_k(ranked, rel, k)
            row["MRR@100"] = reciprocal_rank(ranked, rel)
            row["unjudged_at_10"] = sum((key, rid) not in pool for rid in ranked[:10])
            row["top100"] = " ".join(map(str, ranked))
            block.append(row)
        summary[label] = {m: mean(r[m] for r in block) for m in METRICS}
        summary[label]["unjudged_at_10"] = sum(r["unjudged_at_10"] for r in block)
        # Отдельно показываем, как меняется выдача без запросов с исключениями.
        ordinary = [r for r in block if "без" not in r["text"].lower().split()]
        summary[label]["without_exclusions"] = {
            "queries": len(ordinary), **{m: mean(r[m] for r in ordinary) for m in METRICS}}
        results.extend(block)
    output.mkdir(exist_ok=True, parents=True)
    with (output / "ranking.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(sorted(results, key=lambda r: r["query"]))
    print(json.dumps(summary, indent=2))
    (output / "metrics.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("--out", type=Path, default=HERE / "ranking")
    args = parser.parse_args()
    compare(args.corpus, args.out)
