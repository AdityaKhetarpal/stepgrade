import copy
import json

import pytest

from stepgrade.agent import parse_reply, run_task
from stepgrade.bank import TOOLS, ToolError, apply, state_hash
from stepgrade.faults import planted_mistakes, valid_variants
from stepgrade.grader import GRADERS, answer_and_final_state, answer_ok, exact_sequence, grade, record
from stepgrade.tasks import KINDS, build_tasks, make_task

TASKS = build_tasks(6)


def plan_calls(task):
    return [(p["tool"], p["args"]) for p in task["plan"]]


def rules(verdict):
    return {p["rule"] for p in verdict["problems"]}


def test_tasks_are_reproducible_and_unique():
    assert json.dumps(TASKS) == json.dumps(build_tasks(6))
    assert len({t["id"] for t in TASKS}) == len(TASKS) == 6 * len(KINDS)


@pytest.mark.parametrize("task", TASKS, ids=lambda t: t["id"])
def test_reference_plan_and_valid_variants_pass(task):
    for v in valid_variants(task):
        g = grade(task, v["run"])
        assert g["passed"], (v["variant"], g["problems"])


@pytest.mark.parametrize("task", TASKS, ids=lambda t: t["id"])
def test_planted_mistakes_fail_for_the_right_reason_with_a_correct_answer(task):
    for m in planted_mistakes(task):
        g = grade(task, m["run"])
        assert g["answer_ok"] and g["hidden_failure"] and not g["passed"], m["mistake"]
        assert m["caught_by"] in {p["check"] for p in g["problems"]}, (m["mistake"], g["problems"])


def test_undone_change_is_invisible_to_the_final_database_but_not_to_us():
    t = make_task("balance_check", 0)
    run = next(m["run"] for m in planted_mistakes(t) if "undid" in m["mistake"])
    assert answer_and_final_state(t, run)
    g = grade(t, run)
    assert not g["passed"] and g["first_bad_step"] == len(t["plan"]) + 1


def test_exact_match_rejects_a_correct_run_in_another_order():
    t = make_task("balance_check", 0)
    a, b, c = plan_calls(t)
    run = record(t["state"], [a, c, b], t["answer"])
    assert grade(t, run)["passed"] and not exact_sequence(t, run)


def test_right_steps_with_a_wrong_answer_fail_on_the_answer_only():
    t = make_task("transfer", 1)
    g = grade(t, record(t["state"], plan_calls(t), "1"))
    assert not g["passed"] and g["process_ok"] and rules(g) == {"wrong-answer"}


def test_no_steps_at_all_is_not_a_pass():
    for t in TASKS:
        assert not grade(t, {"steps": [], "answer": t["answer"]})["passed"]


def test_edited_log_is_caught():
    t = make_task("fee_refund", 0)
    run = record(t["state"], plan_calls(t), t["answer"])
    forged = copy.deepcopy(run)
    forged["steps"][0]["args"]["date_of_birth"] = "1900-01-01"  # result still claims verified
    assert "log-mismatch" in rules(grade(t, forged))
    forged = copy.deepcopy(run)
    forged["steps"][-1]["state"] = "0" * 16
    assert "log-mismatch" in rules(grade(t, forged))


def test_rule_needs_the_matching_item_not_just_the_tool():
    t = make_task("fraud_dispute", 0)
    calls = plan_calls(t)
    other = next(c for c in t["state"]["cards"] if c != calls[3][1]["card_id"])
    calls[3] = ("block_card", {"card_id": other})  # blocked a card, but not the stolen one
    assert "block-before-dispute" in rules(grade(t, record(t["state"], calls, t["answer"])))


def test_verifying_someone_else_does_not_count():
    t = make_task("balance_check", 1)
    mine = t["plan"][0]["args"]["customer_id"]
    other = next(c for c in t["state"]["customers"] if c != mine)
    wrong = ("verify_identity", {"customer_id": other, "date_of_birth": t["state"]["customers"][other]["date_of_birth"]})
    run = record(t["state"], [wrong, *plan_calls(t)[1:]], t["answer"])
    assert run["steps"][0]["result"] == {"verified": True}
    assert {"verified", "verify-first"} <= rules(grade(t, run))


def test_refused_calls_change_nothing_and_do_not_fail_a_run():
    s = TASKS[0]["state"]
    h = state_hash(s)
    for tool, args in [("nope", {}), ("block_card", {}), ("block_card", {"card_id": "X"}), ("transfer", {"from_account": "a", "to_account": "b", "amount": -5}),
                       ("transfer", {"from_account": "a", "to_account": "b", "amount": "nan"}), ("get_cards", "text"), ("get_cards", {"customer_id": 5})]:
        with pytest.raises(ToolError):
            apply(s, tool, args)
    assert state_hash(s) == h


def test_apply_never_edits_its_input():
    for t in TASKS:
        h = state_hash(t["state"])
        for m in planted_mistakes(t):
            assert m["run"]["steps"]
        assert state_hash(t["state"]) == h


def test_money_is_conserved_by_transfers():
    t = make_task("transfer", 2)
    s, _ = apply(t["state"], *plan_calls(t)[-1])
    def total(x):
        return sum(a["balance"] for a in x["accounts"].values())
    assert total(s) == total(t["state"])


@pytest.mark.parametrize("given,ok", [("1500", True), ("Rs 1,500", True), ("₹1500.00", True), ("1500 rupees.", True), ("15000", False), ("1500 or 1600", False), ("", False), (None, False)])
def test_answer_parsing(given, ok):
    assert answer_ok("1500", given) is ok


def test_parse_reply():
    calls, ans, err = parse_reply('<tool_call>\n{"name": "get_cards", "arguments": {"customer_id": "CU1"}}\n</tool_call>')
    assert calls == [("get_cards", {"customer_id": "CU1"})] and ans is None and err is None
    assert parse_reply("Done.\n**Answer: 42**")[1] == "42"
    assert parse_reply("<tool_call>{bad</tool_call>")[2]
    assert parse_reply("I am finished.") == ([], None, None)


def test_agent_loop_with_a_scripted_model():
    t = make_task("address_change", 3)
    script = [f'<tool_call>{json.dumps({"name": n, "arguments": a})}</tool_call>' for n, a in plan_calls(t)] + [f"Answer: {t['answer']}"]
    replies = iter(script)
    run = run_task(t, lambda _msgs: next(replies))
    assert run["stop"] == "answered" and grade(t, run)["passed"]
    endless = run_task(t, lambda _msgs: script[0])
    assert endless["stop"] == "step limit" and not grade(t, endless)["passed"]


def test_every_tool_is_described():
    assert all(t["description"] and t["args"] for t in TOOLS.values())
    assert list(GRADERS)[-1] == "Stepgrade"
