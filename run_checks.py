"""확인 문항을 전후 에이전트에 넣어 답을 output/check_answers.csv 에 남긴다. 판정은 data/verdicts.csv 에 사람이 적는다."""
import csv
from pathlib import Path

from agent import ask

ROOT = Path(__file__).parent

with open(ROOT / "data" / "checks.csv", encoding="utf-8-sig", newline="") as f:
    checks = list(csv.DictReader(f))

(ROOT / "output").mkdir(exist_ok=True)
with open(ROOT / "output" / "check_answers.csv", "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(["id", "question", "version", "intent", "triple_count", "answer"])
    for c in checks:
        for version in ("before", "after"):
            r = ask(c["question"], version)
            w.writerow([c["id"], c["question"], version, r["intent"], len(r["triples"]), r["answer"]])
            print(f"## {c['id']} [{version}] {r['answer'][:400]}")
