"""Asks the real AI every question in evaluation/questions.csv and marks each answer PASS, FAIL or ERROR.

python -m event_desk.evaluate               each question twice, results in evaluation/results.csv
python -m event_desk.evaluate --rounds 1    each question once, cheaper
python -m event_desk.evaluate --broken      every AI call fails on purpose, so every line must say ERROR (free)

Plain code does the marking, not another AI. How to write a line in questions.csv:
  must_say      words the answer needs. "|" means or, " + " means and. UNKNOWN means it must say it doesn't know.
  must_not_say  words that make the answer wrong, split by "|"
  source        the file the answer must come from, "|" means or
  ask_first     a question to ask before this one, to test a follow-up
Word matching is simple, so read every FAIL by hand.
"""
import argparse
import csv
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from .chat import choose
from .llm import MODEL, make_client
from .rag import UNKNOWN, Index, answer

FOLDER = Path(__file__).parent.parent / "evaluation"
COLUMNS = ("id", "topic", "ask_first", "question", "expected", "must_say", "must_not_say", "source")
RESULTS = ("result", "id", "round", "topic", "question", "expected", "answer", "sources", "why", "seconds", "model", "run_at")
AT_ONCE = 6


class BrokenClient:
    """Fails on every call, to prove that an error is never counted as a pass."""

    @property
    def chat(self):
        raise ConnectionError("broken on purpose")


def read_questions(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        first = f.readline()
        f.seek(0)  # Excel in some countries saves a CSV with semicolons
        rows = list(csv.DictReader(f, delimiter=";" if first.count(";") > first.count(",") else ","))
    if not rows:
        raise ValueError(f"{path.name} has no questions.")
    for n, row in enumerate(rows, start=2):
        if missing := [c for c in COLUMNS if row.get(c) is None]:
            raise ValueError(f"{path.name} line {n}: missing column {', '.join(missing)}.")
        if not row["question"].strip() or not row["must_say"].strip():  # an empty rule would pass anything
            raise ValueError(f"{path.name} line {n}: question and must_say cannot be empty.")
    return rows


def options(text):
    return [t.strip() for t in text.split("|") if t.strip()]


def says(text, phrase):
    """Whole words only, so 4 is not found inside 40."""
    def plain(t):
        return " ".join(t.lower().replace("\u2019", "'").split())
    return re.search(rf"(?<!\w){re.escape(plain(phrase))}(?!\w)", plain(text)) is not None


def mark(row, text, sources):
    """Returns the reasons the answer is wrong. An empty list is a pass."""
    if row["must_say"].strip() == "UNKNOWN":
        return [] if text == UNKNOWN else ["should have said it does not know"]
    if text == UNKNOWN:
        return ["said it does not know"]
    wrong = [f"does not say: {part.strip()}" for part in row["must_say"].split(" + ")
             if not any(says(text, o) for o in options(part))]
    wrong += [f"should not say: {o}" for o in options(row["must_not_say"]) if says(text, o)]
    files = options(row["source"])
    if files and not any(s.split(":")[0] in files for s in sources):
        wrong.append(f"source is not {row['source']}")
    return wrong


def ask_desk(index, client, question, history=()):
    """The same two steps as the chat page: choose what to do, then answer from the files."""
    action, asked = choose(client, question, history)
    if not asked:
        return f"(no answer: it chose to {action} the guest list)", []
    return answer(index, client, asked, history)


def run_one(index, client, row, number):
    start = time.perf_counter()
    text, sources = "", []
    try:
        history = []
        if first := row["ask_first"].strip():
            history = [(first, ask_desk(index, client, first)[0])]
        text, sources = ask_desk(index, client, row["question"], history)
        wrong = mark(row, text, sources)
        result = "FAIL" if wrong else "PASS"
    except Exception as error:  # one failed call must not stop the other questions
        result, wrong = "ERROR", [f"{type(error).__name__}: {error}"]
    return {**{k: row[k] for k in ("id", "topic", "question", "expected")}, "result": result, "round": number,
            "answer": text, "sources": ", ".join(sources), "why": "; ".join(wrong),
            "seconds": round(time.perf_counter() - start, 1), "model": MODEL,
            "run_at": datetime.now().isoformat(timespec="minutes")}


def evaluate(questions, client, index, rounds=2):
    with ThreadPoolExecutor(AT_ONCE) as pool:
        jobs = [pool.submit(run_one, index, client, row, n) for row in questions for n in range(1, rounds + 1)]
        return [job.result() for job in jobs]


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, choices=range(1, 6), default=2)
    parser.add_argument("--questions", type=Path, default=FOLDER / "questions.csv")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--broken", action="store_true")
    args = parser.parse_args(argv)
    # a broken run never replaces the real results
    out = args.out or FOLDER / ("results-broken.csv" if args.broken else "results.csv")
    try:
        questions = read_questions(args.questions)
        client = BrokenClient() if args.broken else make_client()
        with open(out, "a", encoding="utf-8"):  # before paying for answers: is the file open in Excel?
            pass
    except PermissionError:
        sys.exit(f"FAILED: cannot write {out.name}. Close it in Excel, then run this again.")
    except Exception as error:
        sys.exit(f"FAILED: {type(error).__name__}: {error}")
    results = evaluate(questions, client, Index(), args.rounds)
    with open(out, "w", encoding="utf-8-sig", newline="") as f:  # utf-8-sig: Excel shows accents correctly
        writer = csv.DictWriter(f, RESULTS)
        writer.writeheader()
        writer.writerows(results)
    print()
    for r in results:
        print(f"{r['result']:5} {r['id']:>3} round {r['round']}  {r['question']}" + (f"  <- {r['why']}" if r["why"] else ""))
        if r["result"] == "FAIL":
            print(f"          answer: {r['answer']}")
    passed = sum(r["result"] == "PASS" for r in results)
    print(f"\nSCORE: {passed} of {len(results)} passed ({len(questions)} questions, each asked {args.rounds} time(s))\n"
          f"Saved: {out}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
