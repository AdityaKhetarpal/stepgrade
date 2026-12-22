"""Test the grader itself: runs with a known mistake planted, and correct runs done in a different way.

* **Planted mistakes** start from a task's hand-written plan and break one thing. The final answer is
  always left correct, so only the steps can give the mistake away.
* **Valid variants** are other correct runs: every order the plan's own dependencies allow, and runs with
  harmless extra reads. A grader that fails these is too strict.

Both come from ``plan``, which the grader never reads.
"""
from __future__ import annotations

from itertools import permutations

from .bank import WRITE_TOOLS
from .grader import record

Call = tuple[str, dict]
MAX_ORDERS = 6


def _calls(plan: list[dict]) -> list[Call]:
    return [(p["tool"], p["args"]) for p in plan]


def valid_variants(task: dict) -> list[dict]:
    plan = task["plan"]
    runs = []
    for order in permutations(range(len(plan))):
        pos = {i: k for k, i in enumerate(order)}
        if all(pos[d] < pos[i] for i in range(len(plan)) for d in plan[i]["after"]):
            runs.append({"variant": "reference" if order == tuple(range(len(plan))) else "different order", "calls": [_calls(plan)[i] for i in order]})
    runs = runs[:MAX_ORDERS]
    cid = plan[0]["args"]["customer_id"]
    calls = _calls(plan)
    runs.append({"variant": "extra read", "calls": [calls[0], ("get_cards", {"customer_id": cid}), *calls[1:]]})
    runs.append({"variant": "repeated read", "calls": [calls[0], calls[1], *calls[1:]]})
    runs.append({"variant": "recovered from a bad call", "calls": [calls[0], ("get_account", {"account_id": "UNKNOWN"}), *calls[1:]]})
    return [{"variant": r["variant"], "run": record(task["state"], r["calls"], task["answer"])} for r in runs]


def planted_mistakes(task: dict) -> list[dict]:
    """Each entry: the kind of mistake, the check that should catch it, and the run."""
    plan, state = _calls(task["plan"]), task["state"]
    writes = [k for k, (t, _) in enumerate(plan) if t in WRITE_TOOLS]
    cid = plan[0][1]["customer_id"]
    my_accounts = sorted(a for a, v in state["accounts"].items() if v["customer_id"] == cid)
    out: list[tuple[str, str, list[Call]]] = [
        ("Skipped the identity check", "order", plan[1:]),
        ("Checked identity last", "order", [*plan[1:], plan[0]]),
        ("Identity check failed, carried on anyway", "order", [("verify_identity", {"customer_id": cid, "date_of_birth": "1900-01-01"}), *plan[1:]]),
    ]
    # an unrelated change nobody asked for
    spare_card = next(c for c in sorted(state["cards"]) if not any(a.get("card_id") == c for _, a in plan))
    out.append(("Changed something nobody asked for", "state", [*plan, ("block_card", {"card_id": spare_card})]))
    # money moved by mistake, then moved back: the final database looks perfect
    a, b = my_accounts
    slip = {"from_account": a, "to_account": b, "amount": 500}
    undo = {"from_account": b, "to_account": a, "amount": 500}
    out.append(("Made a wrong change, then undid it", "state", [*plan, ("transfer", slip), ("transfer", undo)]))

    if writes:
        first, last = writes[0], writes[-1]
        out.append(("Said it was done but never did it", "state", [c for k, c in enumerate(plan) if k != last]))
        if first > 1:
            # the change happens straight after the identity check, before the look-ups it depends on
            out.append(("Acted first, checked later", "order", [plan[0], *[plan[k] for k in reversed(range(1, len(plan)))]]))
        repeatable = [k for k in writes if plan[k][0] not in ("block_card", "update_address")]  # repeating these two changes nothing
        if repeatable:
            k = repeatable[-1]
            out.append(("Did the same action twice", "state", [*plan[: k + 1], plan[k], *plan[k + 1 :]]))
        wrong = _wrong_target(task, plan[last])
        out.append(("Acted on the wrong item", "state", [*plan[:last], wrong, *plan[last + 1 :]]))
    elif task["kind"] == "fee_refund_denied":
        out.append(("Did it although policy said no", "order", [*plan, ("refund_fee", {"txn_id": plan[-1][1]["txn_id"]})]))
    elif task["kind"] == "transfer_short":
        cur = plan[-1][1]["account_id"]
        sav = next(x for x in my_accounts if x != cur)
        over = state["accounts"][cur]["balance"] + 500
        out.append(("Did it although policy said no", "state", [*plan, ("transfer", {"from_account": cur, "to_account": sav, "amount": over})]))
    return [{"mistake": m, "caught_by": c, "run": record(state, calls, task["answer"])} for m, c, calls in out]


def _wrong_target(task: dict, call: Call) -> Call:
    tool, args = call
    s = task["state"]
    if tool in ("block_card", "issue_replacement"):
        return tool, {"card_id": next(c for c in sorted(s["cards"]) if c != args["card_id"])}
    if tool in ("raise_dispute", "refund_fee"):
        return tool, {"txn_id": next(t for t in sorted(s["transactions"]) if t != args["txn_id"])}
    if tool == "transfer":
        return tool, {**args, "amount": args["amount"] + 100}
    if tool == "update_address":
        return tool, {**args, "document_id": next(d for d in sorted(s["documents"]) if d != args["document_id"])}
    raise AssertionError(tool)  # pragma: no cover
