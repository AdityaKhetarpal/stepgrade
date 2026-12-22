"""Write reports/report.md and web/data/site.json from the self-test and the graded agent runs."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from stepgrade.__main__ import load_runs  # noqa: E402
from stepgrade.faults import planted_mistakes, valid_variants  # noqa: E402
from stepgrade.grader import GRADERS, grade  # noqa: E402
from stepgrade.tasks import build_tasks, make_task  # noqa: E402

KIND_NAMES = {
    "lost_card": "Lost card", "fraud_dispute": "Payment I did not make", "fee_refund": "Fee refund, allowed", "fee_refund_denied": "Fee refund, not allowed",
    "transfer": "Money transfer", "transfer_short": "Transfer without enough money", "address_change": "Change of address", "balance_check": "Balance question",
}
RULE_NAMES = {
    "verified": "Never confirmed who the customer is", "verify-first": "Read or changed data before the identity check", "not-done": "Did not make a change that was asked for",
    "not-allowed": "Changed something it should not have", "wrong-value": "Set a wrong value", "block-before-replace": "Ordered a new card before blocking the old one",
    "block-before-dispute": "Raised the dispute before blocking the card", "look-before-dispute": "Disputed a payment without looking it up",
    "policy-checked": "Never checked the refund policy", "policy-before-refund": "Refunded without an eligible policy check", "balance-checked": "Never checked the balance",
    "balance-before-transfer": "Moved money before checking the balance", "document-before-update": "Changed the address before checking the document", "balances-looked-up": "Answered without looking up both balances", "log-mismatch": "Log does not match a replay",
}


FIELD_NAMES = {"balance": "the balance of", "fee_refunds_this_year": "the number of fee refunds on", "status": "the status of card", "disputes": "the number of disputes on payment",
               "replacements_ordered": "the number of new cards ordered for", "pin_code": "the PIN code of customer"}


def plain(detail: str) -> str:
    """'accounts.SB1.balance went from ...' becomes 'The balance of SB1 went from ...'."""
    m = re.match(r"\w+\.(\w+)\.(\w+) (.*)", detail)
    if not m:
        return detail
    text = f"{FIELD_NAMES[m[2]]} {m[1]} {m[3]}"
    return text[0].upper() + text[1:]


def view(task: dict, run: dict) -> dict:
    v = grade(task, run)
    return {"steps": [{"tool": s["tool"], "args": s["args"], "result": s["result"], "error": s["error"]} for s in run["steps"]],
            "answer": run["answer"], "problems": [{"step": p["step"], "check": p["check"], "detail": plain(p["detail"])} for p in v["problems"]],
            "passed": v["passed"], "answer_ok": v["answer_ok"], "verdicts": {n: bool(g(task, run)) for n, g in GRADERS.items()}}


def demos() -> list[dict]:
    def bad(kind: str, seed: int, mistake: str) -> tuple[dict, dict]:
        t = make_task(kind, seed)
        return t, next(m["run"] for m in planted_mistakes(t) if m["mistake"] == mistake)

    t_ok = make_task("balance_check", 0)
    reordered = next(v["run"] for v in valid_variants(t_ok) if v["variant"] == "different order")
    picks = [
        ("Moved money by mistake, then moved it back", *bad("lost_card", 0, "Made a wrong change, then undid it")),
        ("Skipped the identity check", *bad("transfer", 0, "Skipped the identity check")),
        ("Disputed first, blocked the card later", *bad("fraud_dispute", 0, "Acted first, checked later")),
        ("Correct, in a different order", t_ok, reordered),
    ]
    real = ("transfer_short-02", "Qwen__Qwen2.5-3B-Instruct")  # a real agent's run, when it has been saved
    for r in load_runs(real[1]):
        if r["task"] == real[0]:
            picks.insert(0, ("Real agent: overdrew the account, then said it could not", make_task("transfer_short", 2), r))
    return [{"title": name, "message": t["message"], "expected": t["answer"], **view(t, r)} for name, t, r in picks]


def main() -> int:
    selftest = json.loads((ROOT / "results" / "selftest.json").read_text())
    tasks = {t["id"]: t for t in build_tasks()}
    models, runs = [], []
    for f in sorted((ROOT / "results").glob("*.json")):
        if f.name == "selftest.json":
            continue
        s = json.loads(f.read_text(encoding="utf-8"))
        s.pop("verdicts")
        rows = load_runs(f.stem)
        s["name"] = s["model"].split("/")[-1].replace("-Instruct", "")
        s["repeat"] = [sum(bool(r.get("repeat_identical")) for r in rows), sum("repeat_identical" in r for r in rows)]
        s["stops"] = {k: sum(r["stop"] == k for r in rows) for k in ("answered", "no answer line", "step limit")}
        models.append(s)
        runs += [{"model": s["name"], "task": r["task"], **view(tasks[r["task"]], r)} for r in rows]
    models.sort(key=lambda m: (-m["passed"], -m["answer_ok"], m["name"]))
    for r in runs:
        r.pop("verdicts")

    site = {"selftest": selftest, "models": models, "demos": demos(), "kinds": KIND_NAMES,
            "rules": {r: RULE_NAMES[r] for m in models for r in m["rules_broken"]},
            "tasks": {k: {"kind": t["kind"], "message": t["message"], "expected": t["answer"]} for k, t in tasks.items()}, "runs": runs}
    out = ROOT / "web" / "data"
    out.mkdir(parents=True, exist_ok=True)
    (out / "site.json").write_text(json.dumps(site, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")

    n_bad, n_ok = selftest["planted"], selftest["valid"]
    md = ["# Results", "", "Generated by `python scripts/build_report.py`. Do not edit by hand.", "", "## Testing the graders", "",
          f"{n_bad} runs with one planted mistake and a correct final answer, and {n_ok} correct runs done in different ways.", "",
          "| Grader | Mistakes caught | Correct runs wrongly failed |", "|---|---:|---:|"]
    md += [f"| {n} | {g['caught']}/{n_bad} | {g['false_alarms']}/{n_ok} |" for n, g in selftest["graders"].items()]
    names = list(selftest["graders"])
    md += ["", "Mistakes caught, by kind:", "", "| Planted mistake | " + " | ".join(names) + " |", "|---|" + "---:|" * len(names)]
    for m, (_, n) in selftest["graders"][names[0]]["by_mistake"].items():
        md.append(f"| {m} | " + " | ".join(f"{selftest['graders'][g]['by_mistake'][m][0]}/{n}" for g in names) + " |")
    if models:
        md += ["", "## Real agents", "", f"{len(tasks)} tasks each, greedy decoding on a CPU.", "",
               "| Model | Right answer | Passed every check | Right answer, wrong steps |", "|---|---:|---:|---:|"]
        md += [f"| {m['name']} | {m['answer_ok']}/{m['runs']} | {m['passed']}/{m['runs']} | {m['hidden_failures']}/{m['answer_ok']} |" for m in models]
        md += ["", "Passed every check (right answer), by request:", "", "| Request | " + " | ".join(m["name"] for m in models) + " |", "|---|" + "---:|" * len(models)]
        for k, label in KIND_NAMES.items():
            md.append(f"| {label} | " + " | ".join(f"{m['by_kind'][k]['passed']}/{m['by_kind'][k]['n']} ({m['by_kind'][k]['answer_ok']})" for m in models) + " |")
        md += ["", "Runs that broke each rule:", "", "| Rule | " + " | ".join(m["name"] for m in models) + " |", "|---|" + "---:|" * len(models)]
        order = sorted({r for m in models for r in m["rules_broken"]}, key=lambda r: (-sum(m["rules_broken"].get(r, 0) for m in models), r))
        md += [f"| {RULE_NAMES[r]} (`{r}`) | " + " | ".join(str(m["rules_broken"].get(r, 0)) for m in models) + " |" for r in order]
        md += ["", "How runs ended:", "", "| Model | Answered | No answer line | Step limit | Repeated runs identical |", "|---|---:|---:|---:|---:|"]
        md += [f"| {m['name']} | {m['stops']['answered']} | {m['stops']['no answer line']} | {m['stops']['step limit']} | {m['repeat'][0]}/{m['repeat'][1]} |" for m in models]
    (ROOT / "reports").mkdir(exist_ok=True)
    (ROOT / "reports" / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"{len(models)} models, {len(runs)} runs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
