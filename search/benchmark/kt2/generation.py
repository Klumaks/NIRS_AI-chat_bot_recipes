"""КТ2. Проверка сохранённых ответов и повторная генерация через локальную Ollama."""
import argparse
import csv
import io
import json
import re
import urllib.request
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
DATA = HERE / "generation"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def require(condition, label):
    if not condition:
        raise ValueError(f"Проверка КТ2 не пройдена: {label}")


def inputs():
    questions = read(HERE / "questions.json")
    docs = {d["doc_id"]: d for d in read(HERE / "documents.json")}
    rows = read(HERE / "small_results.json")["results"]
    cases = read(DATA / "answers.json")
    keys = [f"Q{i:02}" for i in range(1, 16)]
    require(len(docs) == 30 and sorted(cases) == keys, "состав набора")
    require([q["id"] for q in questions] == [r["id"] for r in rows] == keys, "ID вопросов")
    for i, (q, row) in enumerate(zip(questions, rows)):
        key = q["id"]
        ranked = row["ranked"]
        gold = set(q["relevant"])
        require(len(gold) == (3 if i < 10 else 0) and gold <= docs.keys(), key)
        require(len(set(ranked)) == len(ranked) and set(ranked) <= docs.keys(), key)
        require(row["question"] == q["question"] and ranked[:3] == cases[key]["ids"], key)
        cards = json.dumps([docs[d] for d in ranked[:3]], ensure_ascii=False)
        require(cases[key]["context"] == f'Карточки: {cards}\nВопрос: {q["question"]}', key)
    return questions, rows, cases


def score(config, questions, rows, cases):
    tags = list(config["prompts"])
    require(tags == ["P1", "P2", "P3"], "промпты")
    recall, rr = [], []
    counts = {t: {"correct": 0, "rejections": 0, "E3": 0, "formatted_ids": 0} for t in tags}
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", lineterminator="\n")
    writer.writerow(["ID", "Вопрос", "Топ-3", "Документ", "Эталон"] +
                    [f"{t} {s}" for t in tags for s in ("Ответ", "Оценка", "Ошибка", "Комментарий")])
    for q, row in zip(questions, rows):
        k = q["id"]
        gold = set(q["relevant"])
        ranked = row["ranked"]
        pos = next((i for i, d in enumerate(ranked[:30], 1) if d in gold), None)
        if gold:
            recall.append(len(gold.intersection(ranked[:5])) / len(gold))
            rr.append(1 / pos if pos else 0)
        case = cases[k]
        require(set(case["runs"]) == set(tags), k)
        record = [k, q["question"], ", ".join(case["ids"]), pos if pos and pos <= 3 else "нет", q["reference"]]
        for tag in tags:
            run = case["runs"][tag]
            answer, grade = run["answer"], run["grade"]
            allowed = ("точный", "частичный", "неверный") if gold else ("верный отказ", "ошибка")
            require(answer.strip() and grade in allowed, f"{k} {tag}")
            if grade == "точный":
                require(set(re.findall(r"\bD\d{2}\b", answer)) == gold, f"{k} {tag} ссылки")
            count = counts[tag]
            count["correct"] += grade == "точный"
            count["rejections"] += grade == "верный отказ"
            count["E3"] += run["error"] == "E3"
            count["formatted_ids"] += len(gold.intersection(re.findall(r"\[(D\d{2})\]", answer)))
            record.extend([answer, grade, run["error"], run["note"]])
        writer.writerow(record)
    for count in counts.values():
        count["Accuracy"] = count["correct"] / len(recall)
        count["Correct Rejection Rate"] = count["rejections"] / (len(rows) - len(recall))
    metrics = {"Recall@5": mean(recall), "MRR@30": mean(rr), "runs": counts}
    return json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", "\ufeff" + buf.getvalue()


def api(route, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request("http://127.0.0.1:11434/api/" + route, data,
                                 {"Content-Type": "application/json"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=600) as response:
        return json.load(response)


def generate(config, cases, destination):
    model = config["request"]["model"]
    digest = next((m["digest"] for m in api("tags")["models"] if m["name"] == model), None)
    require(digest == config["digest"], "версия модели Ollama")
    version = api("version")["version"]
    with destination.open("x", encoding="utf-8") as file:
        for tag, prompt in config["prompts"].items():
            for key, case in cases.items():
                messages = [{"role": "system", "content": prompt},
                            {"role": "user", "content": case["context"]}]
                body = dict(config["request"], messages=messages)
                result = api("chat", body)
                answer = result["message"]["content"].strip()
                require(answer and result.get("done_reason") == "stop", f"{tag} {key}")
                record = dict(id=key, prompt=tag, request=body, answer=answer, ollama=version, digest=digest)
                print(json.dumps(record, ensure_ascii=False), file=file, flush=True)
                print(tag, key, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--export", action="store_true", help="обновить CSV и JSON по ручным оценкам")
    mode.add_argument("--run", type=Path, help="записать новые ответы в отдельный JSONL")
    args = parser.parse_args()
    config = read(DATA / "config.json")
    questions, rows, cases = inputs()
    if args.run:
        generate(config, cases, args.run)
        return
    metrics, table = score(config, questions, rows, cases)
    print(metrics)
    for name, value in (("metrics.json", metrics), ("comparison.csv", table)):
        path = DATA / name
        if args.export:
            path.write_bytes(value.encode("utf-8"))
        else:
            require(path.read_text(encoding="utf-8") == value, name)


if __name__ == "__main__":
    main()
