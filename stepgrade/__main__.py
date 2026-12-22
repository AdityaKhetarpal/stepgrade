"""Command line: python -m stepgrade {tasks,selftest,run,grade,explain}"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from .faults import planted_mistakes, valid_variants
from .grader import GRADERS, grade
from .tasks import build_tasks

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "results" / "runs"
PER_KIND = 6


def slug(model: str) -> str:
    return model.replace("/", "__")


def load_runs(name: str) -> list[dict]:
    rows = [json.loads(ln) for f in sorted((RUNS / name).glob("*.jsonl")) for ln in f.read_text(encoding="utf-8").splitlines() if ln.strip()]
    return sorted(rows, key=lambda r: r["task"])


def selftest() -> dict:
    """Score each grader on planted mistakes (should fail) and valid variants (should pass)."""
    bad = [(t, m) for t in build_tasks(PER_KIND) for m in planted_mistakes(t)]
    good = [(t, v) for t in build_tasks(PER_KIND) for v in valid_variants(t)]
    out: dict = {"planted": len(bad), "valid": len(good), "graders": {}, "right_check": 0}
    for name, g in GRADERS.items():
        caught = Counter(m["mistake"] for t, m in bad if not g(t, m["run"]))
        out["graders"][name] = {"caught": sum(caught.values()), "false_alarms": sum(not g(t, v["run"]) for t, v in good),
                                "by_mistake": {k: [caught[k], n] for k, n in Counter(m["mistake"] for _, m in bad).items()}}
    out["right_check"] = sum(m["caught_by"] in {p["check"] for p in grade(t, m["run"])["problems"]} for t, m in bad)
    return out


def summarise(name: str) -> dict:
    tasks = {t["id"]: t for t in build_tasks(PER_KIND)}
    runs = load_runs(name)
    got = [r["task"] for r in runs]
    if sorted(got) != sorted(tasks):
        raise SystemExit(f"{name}: expected {len(tasks)} runs, one per task; found {len(got)} ({len(set(got))} different tasks).")
    verdicts = [grade(tasks[r["task"]], r) for r in runs]
    n = len(verdicts)
    broken = Counter(r for v in verdicts for r in {p["rule"] for p in v["problems"] if p["check"] != "answer"})
    checks = Counter(c for v in verdicts for c in {p["check"] for p in v["problems"]})
    return {
        "model": name.replace("__", "/"), "runs": n, "answer_ok": sum(v["answer_ok"] for v in verdicts), "passed": sum(v["passed"] for v in verdicts),
        "hidden_failures": sum(v["hidden_failure"] for v in verdicts), "failed_checks": dict(sorted(checks.items())),
        "rules_broken": dict(sorted(broken.items(), key=lambda kv: (-kv[1], kv[0]))),  # ties by name, so the file never reorders
        "by_kind": {k: {"n": sum(v["kind"] == k for v in verdicts), "answer_ok": sum(v["answer_ok"] for v in verdicts if v["kind"] == k),
                        "passed": sum(v["passed"] for v in verdicts if v["kind"] == k)} for k in dict.fromkeys(v["kind"] for v in verdicts)},
        "verdicts": verdicts,
    }


def main() -> int:
    ap = argparse.ArgumentParser(prog="stepgrade")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("tasks", help="write data/tasks.jsonl")
    sub.add_parser("selftest", help="test the graders on planted mistakes and valid variants")
    p = sub.add_parser("run", help="run a Hugging Face model as the agent")
    p.add_argument("model")
    p.add_argument("--shard", default="0/1")
    p = sub.add_parser("grade", help="grade saved runs")
    p.add_argument("names", nargs="*")
    p = sub.add_parser("explain", help="show one run step by step")
    p.add_argument("name")
    p.add_argument("task")
    a = ap.parse_args()
    tasks = build_tasks(PER_KIND)

    if a.cmd == "tasks":
        (ROOT / "data" / "tasks.jsonl").write_text("".join(json.dumps(t, ensure_ascii=False) + "\n" for t in tasks), encoding="utf-8")
        print(f"{len(tasks)} tasks")
    elif a.cmd == "selftest":
        r = selftest()
        (ROOT / "results" / "selftest.json").write_text(json.dumps(r, indent=1) + "\n")
        print(f"{r['planted']} runs with a planted mistake, {r['valid']} correct runs")
        for name, g in r["graders"].items():
            print(f"  {name:34} caught {g['caught']:3}/{r['planted']}  false alarms {g['false_alarms']:3}/{r['valid']}")
    elif a.cmd == "run":
        from .agent import run_model
        k, n = map(int, a.shard.split("/"))
        out = RUNS / slug(a.model)
        out.mkdir(parents=True, exist_ok=True)
        rows = run_model(a.model, tasks[k::n])
        (out / f"shard{k}of{n}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    elif a.cmd == "grade":
        for name in map(slug, a.names or sorted(d.name for d in RUNS.glob("*") if d.is_dir())):
            s = summarise(name)
            (ROOT / "results" / f"{name}.json").write_text(json.dumps(s, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"{s['model']}: right answer {s['answer_ok']}/{s['runs']}, passed {s['passed']}/{s['runs']}, hidden failures {s['hidden_failures']}")
    elif a.cmd == "explain":
        t = next(t for t in tasks if t["id"] == a.task)
        r = next(r for r in load_runs(slug(a.name)) if r["task"] == a.task)
        v = grade(t, r)
        print(t["message"])
        for n, s in enumerate(r["steps"], 1):
            print(f"{n:2}. {s['tool']}({json.dumps(s['args'], ensure_ascii=False)}) -> {s['error'] or json.dumps(s['result'])}")
            for p in v["problems"]:
                if p["step"] == n:
                    print(f"      FAIL [{p['check']}/{p['rule']}] {p['detail']}")
        for p in v["problems"]:
            if p["step"] is None:
                print(f"    FAIL [{p['check']}/{p['rule']}] {p['detail']}")
        print(f"Answer: {r['answer']} (expected {t['answer']})  ->  {'PASS' if v['passed'] else 'FAIL'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
