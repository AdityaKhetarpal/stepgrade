# Stepgrade: grade every step an AI agent takes

**An agent can give the right answer after doing the wrong things. Stepgrade fails that run and shows the step that broke it.**

**Live site:** https://stepgrade-ak.vercel.app

[![CI](https://github.com/AdityaKhetarpal/stepgrade/actions/workflows/ci.yml/badge.svg)](https://github.com/AdityaKhetarpal/stepgrade/actions/workflows/ci.yml)

Stepgrade runs an agent against a mock bank with 12 tools and 48 customer requests. A run passes only if the order of steps,
every change to the bank's data, and the final answer are all correct.

## Results

Each grader marked 366 runs with one planted mistake but a correct final answer, and 210 correct runs done in different ways.

| Grader | Mistakes caught | Correct runs wrongly failed |
|---|---:|---:|
| Final answer only | 0/366 | 0/210 |
| Answer + final database | 144/366 | 0/210 |
| Exact match to one reference run | 366/366 | 162/210 |
| **Stepgrade** | **366/366** | **0/210** |

- Comparing the final database misses skipped identity checks, and any wrong change the agent later undoes.
- Demanding one exact sequence catches everything, but also fails correct runs that do independent steps in another order.

Three free Qwen models also ran as real agents on all 48 requests, with the bank's procedure in their instructions:

| Agent | Right answer | Passed every check | Right answer, wrong steps |
|---|---:|---:|---:|
| Qwen3-4B | 41/48 | **35/48** | 6 |
| Qwen2.5-3B | 33/48 | **21/48** | 12 |
| Qwen2.5-1.5B | 17/48 | **0/48** | 17 |

- **35 of the 91 right answers came from runs that broke the procedure.** An answer-only check would accept all of them.
- **Every model overdrew the account in every request it could not afford** (18 of 18), although the procedure forbids it.
  Qwen2.5-3B moved the money and then answered `INSUFFICIENT_FUNDS`, which is the correct answer.
- **Qwen2.5-1.5B never checked the customer's identity**, in any of its 48 runs.
- **Qwen2.5-3B invented transaction IDs** instead of looking them up. It then told customers who were not owed a refund the right thing, without ever checking the policy.

Each kind of request has 6 similar tasks, and decoding is greedy, so a model often repeats the same behaviour across all 6. Treat these as 8 behaviours per model rather than 48 independent results.

Full tables: [reports/report.md](reports/report.md).

## How a run is graded

1. **Replay.** Every call is run again on a fresh copy of the starting data. If a recorded result or state hash differs, the log was edited and the run fails.
2. **Order.** Rules such as "check the refund policy before refunding" look for an earlier call with the right arguments *and* the right result.
   A failed identity check, or a check on a different customer, does not count. Steps with no rule between them can go in any order.
3. **State, at every step.** Each task lists the only fields that may change and their final values. Any other change fails the run at the step that made it, even if a later step reverses it.
4. **Answer.** Compared by code, with no AI judge, so the same run always gets the same verdict.

Extra look-ups and calls the bank refuses are noted but do not fail a run.

A rule and an allowed change look like this:

```json
{"id": "policy-before-refund", "type": "before",
 "first": {"tool": ["check_refund_policy"], "args": {"txn_id": "TX181"}, "result": {"eligible": true}},
 "then": {"tool": ["refund_fee"], "args": {}}}

"target": {"accounts.SB9048.balance": 67952, "accounts.SB9048.fee_refunds_this_year": 1}
```

The mock bank is deliberately permissive: it runs calls in any order, allows overdrafts and never blocks an unverified agent.
Agents are given the full procedure in their instructions, so they are graded only on rules they were told.

## Run it

```bash
pip install -e ".[dev]"
pytest -q
python -m stepgrade selftest                                   # test the graders on planted mistakes
python -m stepgrade grade                                      # grade the saved agent runs
pip install -e ".[local]"
python -m stepgrade run Qwen/Qwen2.5-1.5B-Instruct             # run a model as the agent
python -m stepgrade explain Qwen/Qwen2.5-1.5B-Instruct transfer-00   # one run, step by step
```

The Qwen runs use GitHub's free CPU runners: **Actions → Agents → Run workflow**.

To grade your own agent, write one JSON line per task to `results/runs/<name>/runs.jsonl` with `task`, `steps`, `answer` and `stop`.
`stepgrade.grader.record(state, calls, answer)` builds `steps` and `answer` from a list of calls.

## Limitations

- **The planted mistakes and the rules have the same author.** Catching 366 of 366 shows that the grader works as designed, not that it would catch every possible mistake.
- **Each task allows one correct end state.** Splitting one transfer into two smaller ones fails, on purpose.
- **The rules are written by hand** for each of the 8 request types. A new domain needs its own rules.
- **An answer must be on an `Answer:` line**, as the instructions say. 19 of the Qwen2.5-1.5B runs and 2 of the Qwen2.5-3B runs never wrote one, and count as wrong even if the value appears elsewhere.
- **The bank is synthetic**, with short English requests that state everything the agent needs.

## Layout

```
stepgrade/
  bank.py      the mock bank: 12 tools, each a pure function of (state, call)
  tasks.py     8 kinds of request with their rules, allowed changes and a reference plan
  grader.py    the grader, and three simpler graders to compare with
  faults.py    planted mistakes and valid variants, used to test the graders
  agent.py     runs a local model as the agent
data/          tasks.jsonl (48 tasks)
results/       self-test, step logs and verdicts
reports/       report.md
web/           the live site
```

MIT licensed. Project 2 of a 12-project series on AI evaluation. Project 1: [Goldenset](https://github.com/AdityaKhetarpal/goldenset).
