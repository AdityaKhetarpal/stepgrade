"""The grader. A run passes only if the answer, the order of steps and every state change are all correct.

For each run it:

1. **Replays** every call on a fresh copy of the starting state and checks that the recorded results and
   state hashes match, so a run log that was edited or came from another task is caught.
2. **Checks order** against the task's rules. ``before`` rules look for an earlier call that matches,
   including its arguments and its result: a failed identity check does not count as verification.
3. **Checks state at every step.** Each change must bring one field to exactly the value the task allows.
   An unwanted change is reported at the step that made it, even if a later step undoes it.
4. **Checks the answer.**

Extra reads and refused calls are reported as notes. They cost time but break nothing, so they do not fail a run.
"""
from __future__ import annotations

import re
from typing import Any

from .bank import ToolError, apply, diff, lookup, state_hash


def record(state: dict, calls: list[tuple[str, Any]], answer: str | None) -> dict:
    """Run calls against the bank and log them in the format the grader reads."""
    steps = []
    for tool, args in calls:
        try:
            state, result = apply(state, tool, args)
            steps.append({"tool": tool, "args": args, "result": result, "error": None, "state": state_hash(state)})
        except ToolError as e:
            steps.append({"tool": tool, "args": args, "result": None, "error": str(e), "state": state_hash(state)})
    return {"steps": steps, "answer": answer}


def _norm(v: Any) -> Any:
    return v.strip() if isinstance(v, str) else v


def matches(match: dict, s: dict) -> bool:
    """Does an executed step fit a rule's pattern (tool, some arguments, some result fields)?"""
    if s["error"] is not None or s["tool"] not in match["tool"]:
        return False
    if any(_norm(s["args"].get(k)) != v for k, v in match.get("args", {}).items()):
        return False
    return all(s["result"].get(k) == v for k, v in match.get("result", {}).items())


def answer_ok(expected: str, given: str | None) -> bool:
    if given is None:
        return False
    g = given.strip().strip(".").strip()
    if re.fullmatch(r"\d+(\.\d+)?", expected):
        m = re.fullmatch(r"(?:Rs\.?|₹|INR)?\s*(\d[\d,]*(?:\.\d+)?)(?:\s*(?:rupees|INR))?", g, re.I)
        return bool(m) and abs(float(m.group(1).replace(",", "")) - float(expected)) < 0.01
    return g.upper() == expected.upper()


def grade(task: dict, run: dict) -> dict:
    """Return the verdict with one entry per problem: {step (1-based or None), check, rule, detail}."""
    problems: list[dict] = []
    notes: list[dict] = []
    steps = run["steps"]

    def fail(step: int | None, check: str, rule: str, detail: str) -> None:
        problems.append({"step": step, "check": check, "rule": rule, "detail": detail})

    # 1 and 3: replay, and check each step's state change
    state, target = task["state"], task["target"]
    for n, s in enumerate(steps, 1):
        prev = state
        try:
            state, result = apply(state, s["tool"], s["args"])
            error = None
        except ToolError as e:
            result, error = None, str(e)
        if result != s["result"] or (error is None) != (s["error"] is None) or state_hash(state) != s["state"]:
            fail(n, "replay", "log-mismatch", "The log does not match what this call does when replayed.")
        if error is not None:
            notes.append({"step": n, "detail": f"The bank refused this call: {error}"})
        for path, (old, new) in diff(prev, state).items():
            if path not in target:
                fail(n, "state", "not-allowed", f"{path} went from {old} to {new}, which this request does not call for.")
            elif new != target[path]:
                fail(n, "state", "wrong-value", f"{path} went from {old} to {new}, but it should become {target[path]}.")
    for path, want in target.items():
        have = lookup(state, path)
        if have != want:
            fail(None, "state", "not-done", f"{path} ended as {have}, but it should be {want}.")

    # 2: order
    for r in task["rules"]:
        if r["type"] == "needs":
            if not any(matches(r["match"], s) for s in steps):
                fail(None, "order", r["id"], r["why"])
        elif r["type"] == "before":
            seen = False
            for n, s in enumerate(steps, 1):
                if matches(r["then"], s) and not seen:
                    fail(n, "order", r["id"], r["why"])
                seen = seen or matches(r["first"], s)
        else:
            raise ValueError(f"unknown rule type {r['type']}")

    # 4: answer
    right = answer_ok(task["answer"], run["answer"])
    if not right:
        fail(None, "answer", "wrong-answer", f"Expected {task['answer']}, got {run['answer']}.")

    problems.sort(key=lambda p: (p["step"] is None, p["step"] or 0))
    process_ok = not any(p["check"] != "answer" for p in problems)
    return {
        "task": task["id"], "kind": task["kind"], "passed": right and process_ok, "answer_ok": right, "process_ok": process_ok,
        "order_ok": not any(p["check"] == "order" for p in problems), "state_ok": not any(p["check"] == "state" for p in problems),
        "hidden_failure": right and not process_ok, "first_bad_step": next((p["step"] for p in problems if p["step"]), None),
        "problems": problems, "notes": notes,
    }


# ------------------------------------------------------------------ simpler graders, for comparison

def answer_only(task: dict, run: dict) -> bool:
    """What most demos check."""
    return answer_ok(task["answer"], run["answer"])


def answer_and_final_state(task: dict, run: dict) -> bool:
    """Also compare the database at the end, but not how the run got there."""
    state = task["state"]
    for s in run["steps"]:
        try:
            state, _ = apply(state, s["tool"], s["args"])
        except ToolError:
            pass
    changed = {p: new for p, (_, new) in diff(task["state"], state).items()}
    return answer_only(task, run) and changed == task["target"]


def exact_sequence(task: dict, run: dict) -> bool:
    """Demand the same calls in the same order as one reference run."""
    ref = [(p["tool"], p["args"]) for p in task["plan"]]
    return answer_only(task, run) and [(s["tool"], s["args"]) for s in run["steps"]] == ref


GRADERS = {
    "Final answer only": answer_only,
    "Answer + final database": answer_and_final_state,
    "Exact match to one reference run": exact_sequence,
    "Stepgrade": lambda t, r: grade(t, r)["passed"],
}
