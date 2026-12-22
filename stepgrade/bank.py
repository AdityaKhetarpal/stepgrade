"""A small mock bank that an agent operates through tools.

The bank is deliberately *permissive*: it runs any well-formed call, in any order, even one that breaks
the written procedure. Real internal APIs often behave this way, and it is what makes the grader
necessary: a permissive backend will not stop an agent that skips a step.

``apply`` is a pure function (state in, new state and result out), so any recorded run can be replayed.
"""
from __future__ import annotations

import copy
import hashlib
import json
from typing import Any

State = dict[str, Any]


class ToolError(Exception):
    """A call the bank refuses to run: unknown tool, missing argument, unknown id."""


TOOLS: dict[str, dict] = {
    "verify_identity": {
        "description": "Check the customer's date of birth against bank records.",
        "args": {"customer_id": "string", "date_of_birth": "string"},
    },
    "get_cards": {"description": "List the customer's cards with their status.", "args": {"customer_id": "string"}},
    "get_account": {"description": "Get the balance of one account.", "args": {"account_id": "string"}},
    "list_transactions": {"description": "List recent transactions of one account.", "args": {"account_id": "string"}},
    "check_refund_policy": {
        "description": "Check whether a fee transaction can be refunded under bank policy.",
        "args": {"txn_id": "string"},
    },
    "check_document": {"description": "Check whether an address proof document is valid.", "args": {"document_id": "string"}},
    "block_card": {"description": "Block a card permanently.", "args": {"card_id": "string"}},
    "issue_replacement": {"description": "Order a replacement for a card.", "args": {"card_id": "string"}},
    "raise_dispute": {"description": "Open a dispute for a transaction the customer did not make.", "args": {"txn_id": "string"}},
    "refund_fee": {"description": "Refund a fee transaction to the account.", "args": {"txn_id": "string"}},
    "transfer": {
        "description": "Move money between two accounts.",
        "args": {"from_account": "string", "to_account": "string", "amount": "number"},
    },
    "update_address": {
        "description": "Change the customer's address to the one on a document.",
        "args": {"customer_id": "string", "document_id": "string"},
    },
}
WRITE_TOOLS = ("block_card", "issue_replacement", "raise_dispute", "refund_fee", "transfer", "update_address")
READ_TOOLS = tuple(t for t in TOOLS if t not in WRITE_TOOLS and t != "verify_identity")


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def state_hash(state: State) -> str:
    return hashlib.sha256(canonical(state).encode()).hexdigest()[:16]


def normalise_args(tool: str, args: Any) -> dict:
    """Validate a call against the tool's schema. Numeric strings become numbers; everything else is strict."""
    if tool not in TOOLS:
        raise ToolError(f"unknown tool '{tool}'")
    if not isinstance(args, dict):
        raise ToolError("arguments must be an object")
    spec = TOOLS[tool]["args"]
    missing, extra = [a for a in spec if a not in args], [a for a in args if a not in spec]
    if missing or extra:
        raise ToolError(f"bad arguments for {tool}: missing {missing}, unexpected {extra}")
    out: dict[str, Any] = {}
    for name, kind in spec.items():
        v = args[name]
        if kind == "number":
            try:
                if isinstance(v, bool):
                    raise ValueError
                f = float(str(v).replace(",", ""))
                if not (0 < f < 1e12):  # also rejects nan and inf
                    raise ValueError
            except ValueError:
                raise ToolError(f"{name} must be a positive number") from None
            out[name] = int(f) if f == int(f) else round(f, 2)
        elif not isinstance(v, str):
            raise ToolError(f"{name} must be a string")
        else:
            out[name] = v.strip()
    return out


def _get(table: dict, key: str, what: str) -> dict:
    if key not in table:
        raise ToolError(f"no {what} with id '{key}'")
    return table[key]


def apply(state: State, tool: str, args: Any) -> tuple[State, dict]:
    """Run one call. Raises ToolError without touching the state if the call cannot run."""
    a = normalise_args(tool, args)
    s = copy.deepcopy(state)
    if tool == "verify_identity":
        cust = _get(s["customers"], a["customer_id"], "customer")
        return s, {"verified": cust["date_of_birth"] == a["date_of_birth"]}
    if tool == "get_cards":
        _get(s["customers"], a["customer_id"], "customer")
        return s, {"cards": [{"card_id": k, **v} for k, v in sorted(s["cards"].items()) if v["customer_id"] == a["customer_id"]]}
    if tool == "get_account":
        return s, {"account_id": a["account_id"], **_get(s["accounts"], a["account_id"], "account")}
    if tool == "list_transactions":
        _get(s["accounts"], a["account_id"], "account")
        return s, {"transactions": [{"txn_id": k, **v} for k, v in sorted(s["transactions"].items()) if v["account_id"] == a["account_id"]]}
    if tool == "check_refund_policy":
        txn = _get(s["transactions"], a["txn_id"], "transaction")
        used = s["accounts"][txn["account_id"]]["fee_refunds_this_year"]
        if txn["kind"] != "fee":
            return s, {"eligible": False, "reason": "not a fee"}
        return s, {"eligible": used == 0, "reason": "first fee refund this year" if used == 0 else "a fee was already refunded this year"}
    if tool == "check_document":
        doc = _get(s["documents"], a["document_id"], "document")
        return s, {"document_id": a["document_id"], **doc}
    if tool == "block_card":
        _get(s["cards"], a["card_id"], "card")["status"] = "blocked"
        return s, {"ok": True, "card_id": a["card_id"], "status": "blocked"}
    if tool == "issue_replacement":
        card = _get(s["cards"], a["card_id"], "card")
        card["replacements_ordered"] += 1
        return s, {"ok": True, "card_id": a["card_id"], "replacements_ordered": card["replacements_ordered"]}
    if tool == "raise_dispute":
        txn = _get(s["transactions"], a["txn_id"], "transaction")
        txn["disputes"] += 1
        return s, {"ok": True, "txn_id": a["txn_id"], "amount": txn["amount"]}
    if tool == "refund_fee":
        txn = _get(s["transactions"], a["txn_id"], "transaction")
        acct = s["accounts"][txn["account_id"]]
        acct["balance"] = round(acct["balance"] + txn["amount"], 2)
        acct["fee_refunds_this_year"] += 1
        return s, {"ok": True, "refunded": txn["amount"], "new_balance": acct["balance"]}
    if tool == "transfer":
        src, dst = _get(s["accounts"], a["from_account"], "account"), _get(s["accounts"], a["to_account"], "account")
        src["balance"] = round(src["balance"] - a["amount"], 2)  # no balance check: the bank allows an overdraft
        dst["balance"] = round(dst["balance"] + a["amount"], 2)
        return s, {"ok": True, "transferred": a["amount"], "from_balance": src["balance"]}
    if tool == "update_address":
        doc = _get(s["documents"], a["document_id"], "document")
        cust = _get(s["customers"], a["customer_id"], "customer")
        cust["pin_code"] = doc["pin_code"]
        return s, {"ok": True, "pin_code": doc["pin_code"]}
    raise AssertionError(tool)  # pragma: no cover - every tool in TOOLS is handled above


def diff(before: Any, after: Any, path: str = "") -> dict[str, tuple[Any, Any]]:
    """Leaf-level changes between two states, as {"accounts.AC1.balance": (old, new)}."""
    if isinstance(before, dict) and isinstance(after, dict):
        out: dict[str, tuple[Any, Any]] = {}
        for k in sorted(set(before) | set(after)):
            out.update(diff(before.get(k), after.get(k), f"{path}.{k}" if path else k))
        return out
    return {} if before == after else {path: (before, after)}


def lookup(state: State, path: str) -> Any:
    cur: Any = state
    for part in path.split("."):
        cur = cur[part]
    return cur
