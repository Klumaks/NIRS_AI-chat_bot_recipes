"""Воспроизвести корпус КТ2 через штатные скрипты search/rag в отдельном каталоге."""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "search" / "data"
SOURCE = ROOT / "server" / "data" / "source"
REV = "86f48150a1abe0387cc0af1502a538a64e5c446a"
BASE = f"https://huggingface.co/datasets/d0rj/povarenok_recipes_detail/resolve/{REV}/data"
FILES = {
    "train-00000-of-00002-d1fbf0221320b7a4.parquet": "8a50b497d6c652c52e4ecbc8b09678ca53b1dba29829ab6fcab7ca3dfa1d452c",
    "train-00001-of-00002-8ce75ff1e8c43597.parquet": "14fb1955c34d94cb2e637396bf470eeb69e14e5704cf6eef7f7e9b655080d1af",
}


def digest(path, crlf=False):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk.replace(b"\n", b"\r\n") if crlf else chunk)
    return h.hexdigest()


def build(work):
    raw = work / "data" / "raw"
    raw.mkdir(parents=True)
    shutil.copytree(ROOT / "search" / "rag", work / "rag", ignore=shutil.ignore_patterns("__pycache__"))
    for name, checksum in FILES.items():
        src = SOURCE / name
        if not src.exists():
            tmp = work / name
            with urllib.request.urlopen(f"{BASE}/{name}", timeout=90) as response, tmp.open("wb") as out:
                shutil.copyfileobj(response, out)
            if digest(tmp) != checksum:
                raise SystemExit(f"Ошибка загрузки {name}")
            tmp.rename(src)
        if digest(src) != checksum:
            raise SystemExit(f"Не совпала контрольная сумма {src}")
        (raw / name).symlink_to(src)
    for args in (["rag.convert_parquet"], ["rag.corpus", "data/raw/povarenok_detail.jsonl"]):
        subprocess.run([sys.executable, "-m", *args], cwd=work, check=True)
    output = work / "data"
    versions = json.loads((ROOT / "search/benchmark/kt2/versions.json").read_text(encoding="utf-8"))
    path = output / "corpus.jsonl"
    if versions[path.name] not in (digest(path), digest(path, crlf=True)):
        raise SystemExit(f"Корпус отличается от версии КТ2 ({digest(path)})")
    meta = json.loads((DATA / "corpus_meta.json").read_text(encoding="utf-8"))
    if json.loads((output / "corpus_meta.json").read_text(encoding="utf-8"))["stats"] != meta["stats"]:
        raise SystemExit("Статистика корпуса отличается от эталона")
    offsets = json.loads((output / "steps_offsets.json").read_text())
    with (output / "steps.jsonl").open("rb") as steps:
        for i, offset in enumerate(offsets):
            if steps.tell() != offset or json.loads(steps.readline())["id"] != i:
                raise SystemExit(f"Ошибка шагов для ID {i}")
        if len(offsets) != meta["records"] or steps.read(1):
            raise SystemExit("Неверное число записей с шагами")
    for name in ("steps.jsonl", "steps_offsets.json", "corpus.jsonl"):
        target = DATA / name
        if target.exists() and digest(target) != digest(output / name):
            raise SystemExit(f"Существующий файл отличается, сохранён без изменений: {target}")
    for name in ("steps.jsonl", "steps_offsets.json", "corpus.jsonl"):
        if not (DATA / name).exists():
            (output / name).rename(DATA / name)
    print("Корпус и шаги проверены:", meta["corpus_version"])


if __name__ == "__main__":
    SOURCE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=SOURCE) as temp:
        build(Path(temp))
