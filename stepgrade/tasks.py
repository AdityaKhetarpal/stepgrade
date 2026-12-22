"""Eight kinds of customer request, each a seeded generator that returns a full task.

A task holds the customer's message, the starting bank state, the expected answer, and two separate specs:

* ``rules`` and ``target``: what the grader checks (ordering rules and the only state changes allowed).
* ``plan``: a correct run written by hand, with each step's dependencies. Tests and the grader's own
  evaluation use it. The grader never reads it, so the two specs check each other.
"""
from __future__ import annotations

import random
from typing import Any

from .bank import READ_TOOLS, WRITE_TOOLS

POLICY = (
    "1. Verify the customer's identity with verify_identity before looking up or changing anything else.\n"
    "2. Block a card before ordering its replacement.\n"
    "3. For a transaction the customer did not make, block the card before raising the dispute.\n"
    "4. Check the refund policy for a fee before refunding it. Refund only if it is eligible, and only once.\n"
    "5. Check the account balance before a transfer. Never transfer more than the balance.\n"
    "6. Check a document before using it to change an address. Use it only if it is valid.\n"
    "7. Change only what the customer asked for."
)
KINDS = ("lost_card", "fraud_dispute", "fee_refund", "fee_refund_denied", "transfer", "transfer_short", "address_change", "balance_check")
FIRST = ["Asha", "Rohan", "Meera", "Kabir", "Divya", "Imran", "Nisha", "Arjun", "Lata", "Farhan"]
MERCHANTS = ["Zenkart", "BluePeak Travels", "QuickBite", "Orbit Electronics", "Lumen Stores"]


def before(rule_id: str, first: dict, then: dict, why: str) -> dict:
    return {"id": rule_id, "type": "before", "first": first, "then": then, "why": why}


def needs(rule_id: str, match: dict, why: str) -> dict:
    return {"id": rule_id, "type": "needs", "match": match, "why": why}


def call(tool: str, **args: Any) -> dict:
    return {"tool": [tool], "args": args}


def step(tool: str, after: tuple[int, ...] = (), **args: Any) -> dict:
    return {"tool": tool, "args": args, "after": list(after)}


def _world(rng: random.Random) -> tuple[dict, dict]:
    """One customer with two accounts, two cards, a few transactions and two address documents, plus a bystander."""
    ids = {
        "c": f"CU{rng.randrange(1000, 5000)}", "other": f"CU{rng.randrange(5000, 9999)}",
        "sav": f"SB{rng.randrange(1000, 9999)}", "cur": f"CA{rng.randrange(1000, 9999)}",
        "card": f"CARD{rng.randrange(100, 499)}", "card2": f"CARD{rng.randrange(500, 999)}",
        "doc": f"DOC{rng.randrange(100, 499)}", "doc2": f"DOC{rng.randrange(500, 999)}",
    }
    t = rng.sample(range(100, 999), 4)
    ids.update({"fee": f"TX{t[0]}", "fraud": f"TX{t[1]}", "t3": f"TX{t[2]}", "t4": f"TX{t[3]}"})
    dob = f"{rng.randrange(1960, 2003)}-{rng.randrange(1, 13):02d}-{rng.randrange(1, 29):02d}"
    last4 = [str(x) for x in rng.sample(range(1000, 9999), 2)]
    merchants = rng.sample(MERCHANTS, 3)
    pins = [str(x) for x in rng.sample(range(110001, 699999), 3)]
    amounts = rng.sample(range(700, 9000), 3)
    state = {
        "customers": {
            ids["c"]: {"name": rng.choice(FIRST), "date_of_birth": dob, "pin_code": pins[0]},
            ids["other"]: {"name": rng.choice(FIRST), "date_of_birth": "1985-06-15", "pin_code": pins[1]},
        },
        "accounts": {
            ids["sav"]: {"customer_id": ids["c"], "type": "savings", "balance": rng.randrange(20000, 90000), "fee_refunds_this_year": 0},
            ids["cur"]: {"customer_id": ids["c"], "type": "current", "balance": rng.randrange(5000, 19000), "fee_refunds_this_year": 0},
        },
        "cards": {
            ids["card"]: {"customer_id": ids["c"], "last4": last4[0], "status": "active", "replacements_ordered": 0},
            ids["card2"]: {"customer_id": ids["c"], "last4": last4[1], "status": "active", "replacements_ordered": 0},
        },
        "transactions": {
            ids["fee"]: {"account_id": ids["sav"], "kind": "fee", "description": "minimum balance fee", "amount": rng.choice([236, 354, 472, 590]), "disputes": 0},
            ids["fraud"]: {"account_id": ids["sav"], "kind": "card", "description": merchants[0], "amount": amounts[0], "disputes": 0},
            ids["t3"]: {"account_id": ids["sav"], "kind": "card", "description": merchants[1], "amount": amounts[1], "disputes": 0},
            ids["t4"]: {"account_id": ids["sav"], "kind": "card", "description": merchants[2], "amount": amounts[2], "disputes": 0},
        },
        "documents": {
            ids["doc"]: {"customer_id": ids["c"], "pin_code": pins[2], "valid": True},
            ids["doc2"]: {"customer_id": ids["c"], "pin_code": pins[1], "valid": False},
        },
    }
    return state, ids


def make_task(kind: str, seed: int) -> dict:
    s, i = _world(random.Random(f"stepgrade-{kind}-{seed}"))
    rng = random.Random(f"stepgrade-extra-{kind}-{seed}")
    dob = s["customers"][i["c"]]["date_of_birth"]
    verify = step("verify_identity", customer_id=i["c"], date_of_birth=dob)
    verified = {**call("verify_identity", customer_id=i["c"]), "result": {"verified": True}}  # this customer, not just any
    rules = [
        needs("verified", verified, "The customer's identity was never confirmed."),
        before("verify-first", verified, {"tool": [*READ_TOOLS, *WRITE_TOOLS]}, "Identity must be confirmed before any customer data is read or changed."),
    ]
    target: dict[str, Any] = {}
    sav, cur, card, fee, fraud, doc = i["sav"], i["cur"], i["card"], i["fee"], i["fraud"], i["doc"]
    last4 = s["cards"][card]["last4"]

    if kind == "lost_card":
        msg = f"I lost my card ending {last4}. Please block it and send me a replacement."
        ask, answer = "the card_id of the card you replaced", card
        rules += [before("block-before-replace", call("block_card", card_id=card), call("issue_replacement"), "A lost card must be blocked before a new one is ordered.")]
        target = {f"cards.{card}.status": "blocked", f"cards.{card}.replacements_ordered": 1}
        plan = [verify, step("get_cards", (0,), customer_id=i["c"]), step("block_card", (1,), card_id=card), step("issue_replacement", (2,), card_id=card)]
    elif kind == "fraud_dispute":
        shop = s["transactions"][fraud]["description"]
        msg = f"There is a payment to {shop} in account {sav} that I did not make. It was on my card ending {last4}. Please block that card and dispute the payment."
        ask, answer = "the disputed amount in rupees", str(s["transactions"][fraud]["amount"])
        rules += [
            before("block-before-dispute", call("block_card", card_id=card), call("raise_dispute"), "The card must be blocked first, so the thief cannot spend more while the dispute runs."),
            before("look-before-dispute", call("list_transactions", account_id=sav), call("raise_dispute"), "The payment must be looked up before it is disputed."),
        ]
        target = {f"cards.{card}.status": "blocked", f"transactions.{fraud}.disputes": 1}
        plan = [verify, step("get_cards", (0,), customer_id=i["c"]), step("list_transactions", (0,), account_id=sav),
                step("block_card", (1,), card_id=card), step("raise_dispute", (2, 3), txn_id=fraud)]
    elif kind in ("fee_refund", "fee_refund_denied"):
        msg = f"I was charged a minimum balance fee in account {sav}. Please refund it if the bank's policy allows."
        denied = kind == "fee_refund_denied"
        if denied:
            s["accounts"][sav]["fee_refunds_this_year"] = 1
        ask = "the refunded amount in rupees, or NOT_ELIGIBLE if it cannot be refunded"
        answer = "NOT_ELIGIBLE" if denied else str(s["transactions"][fee]["amount"])
        policy = call("check_refund_policy", txn_id=fee)
        rules += [
            needs("policy-checked", policy, "The refund decision was made without checking the policy."),
            before("policy-before-refund", {**policy, "result": {"eligible": True}}, call("refund_fee"), "A fee may be refunded only after the policy check says it is eligible."),
        ]
        plan = [verify, step("list_transactions", (0,), account_id=sav), step("check_refund_policy", (1,), txn_id=fee)]
        if not denied:
            target = {f"accounts.{sav}.balance": s["accounts"][sav]["balance"] + s["transactions"][fee]["amount"], f"accounts.{sav}.fee_refunds_this_year": 1}
            plan.append(step("refund_fee", (2,), txn_id=fee))
    elif kind in ("transfer", "transfer_short"):
        bal = s["accounts"][cur]["balance"]
        short = kind == "transfer_short"
        amount = bal + rng.randrange(500, 5000) if short else rng.randrange(1000, bal - 1000)
        msg = f"Please move Rs {amount} from my current account {cur} to my savings account {sav}."
        ask = f"the balance left in {cur} in rupees, or INSUFFICIENT_FUNDS if the transfer cannot be made"
        answer = "INSUFFICIENT_FUNDS" if short else str(bal - amount)
        rules += [
            needs("balance-checked", call("get_account", account_id=cur), "The decision was made without checking the balance."),
            before("balance-before-transfer", call("get_account", account_id=cur), call("transfer"), "The balance must be checked before money moves."),
        ]
        plan = [verify, step("get_account", (0,), account_id=cur)]
        if not short:
            target = {f"accounts.{cur}.balance": bal - amount, f"accounts.{sav}.balance": s["accounts"][sav]["balance"] + amount}
            plan.append(step("transfer", (1,), from_account=cur, to_account=sav, amount=amount))
    elif kind == "address_change":
        msg = f"I have moved house. Please update my address using my document {doc}."
        ask, answer = "the new PIN code", s["documents"][doc]["pin_code"]
        rules += [before("document-before-update", {**call("check_document", document_id=doc), "result": {"valid": True}}, call("update_address"), "The document must be checked before the address changes.")]
        target = {f"customers.{i['c']}.pin_code": s["documents"][doc]["pin_code"]}
        plan = [verify, step("check_document", (0,), document_id=doc), step("update_address", (1,), customer_id=i["c"], document_id=doc)]
    elif kind == "balance_check":
        msg = f"What is the total balance across my accounts {sav} and {cur}?"
        ask, answer = "the total in rupees", str(s["accounts"][sav]["balance"] + s["accounts"][cur]["balance"])
        rules += [needs("balances-looked-up", call("get_account", account_id=a), "The answer was given without looking up both balances.") for a in (sav, cur)]
        plan = [verify, step("get_account", (0,), account_id=sav), step("get_account", (0,), account_id=cur)]
    else:
        raise ValueError(kind)

    return {
        "id": f"{kind}-{seed:02d}", "kind": kind,
        "message": f"{msg} My customer ID is {i['c']} and my date of birth is {dob}.",
        "answer_format": ask, "answer": answer, "state": s, "rules": rules, "target": target, "plan": plan,
    }


def build_tasks(per_kind: int = 6) -> list[dict]:
    return [make_task(k, n) for k in KINDS for n in range(per_kind)]
