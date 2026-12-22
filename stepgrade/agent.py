"""Run a local Hugging Face model as the bank agent, one tool call at a time, with no randomness."""
from __future__ import annotations

import json
import re
import time

from .bank import TOOLS, ToolError, apply, state_hash
from .tasks import POLICY

MAX_STEPS = 12
MAX_NEW_TOKENS = 256
SYSTEM = (
    "You are a customer-support agent for a bank. Use the tools to handle the request, one tool call at a time, and wait for each result.\n"
    "Follow the bank's procedure exactly:\n" + POLICY + "\n"
    "When the request is fully handled, reply without a tool call and end with one line of the form 'Answer: <value>'."
)


def tool_schemas() -> list[dict]:
    return [{"type": "function", "function": {"name": n, "description": t["description"], "parameters": {
        "type": "object", "properties": {a: {"type": k} for a, k in t["args"].items()}, "required": list(t["args"])}}} for n, t in TOOLS.items()]


def parse_reply(text: str) -> tuple[list[tuple[str, object]], str | None, str | None]:
    """Return (tool calls, final answer, parse error). Tool calls win over an answer in the same reply."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    calls, error = [], None
    for block in re.findall(r"<tool_call>\s*(.*?)\s*(?:</tool_call>|\Z)", text, flags=re.S):
        try:
            obj = json.loads(block)
            calls.append((str(obj["name"]), obj.get("arguments", {})))
        except (json.JSONDecodeError, KeyError, TypeError):
            error = "The tool call was not valid JSON."
    if calls:
        return calls, None, error
    found = re.findall(r"answer\s*:\s*(.+)", text, flags=re.I)
    return [], (found[-1].strip().strip("*`'\" ") if found and not error else None), error


def run_task(task: dict, generate) -> dict:
    """Drive one task. ``generate`` maps a message list to the model's reply text."""
    msgs = [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"{task['message']}\n\nFinish with 'Answer: ' followed by {task['answer_format']}."}]
    state, steps, answer, stop = task["state"], [], None, "step limit"
    for _ in range(MAX_STEPS):
        text = generate(msgs)
        msgs.append({"role": "assistant", "content": text})
        calls, answer, error = parse_reply(text)
        if not calls:
            if error:
                msgs.append({"role": "user", "content": error + " Send it again."})
                continue
            stop = "answered" if answer is not None else "no answer line"
            break
        for tool, args in calls:
            try:
                state, result = apply(state, tool, args)
                steps.append({"tool": tool, "args": args, "result": result, "error": None, "state": state_hash(state)})
            except ToolError as e:
                result = {"error": str(e)}
                steps.append({"tool": tool, "args": args, "result": None, "error": str(e), "state": state_hash(state)})
            msgs.append({"role": "tool", "name": tool, "content": json.dumps(result)})
    return {"task": task["id"], "steps": steps, "answer": answer, "stop": stop, "replies": [m["content"] for m in msgs if m["role"] == "assistant"]}


def hf_generator(model_id: str):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    torch.manual_seed(0)
    tok = AutoTokenizer.from_pretrained(model_id)
    model = AutoModelForCausalLM.from_pretrained(model_id, dtype=torch.bfloat16, low_cpu_mem_usage=True)
    model.eval()
    tools = tool_schemas()

    def generate(msgs: list[dict]) -> str:
        prompt = tok.apply_chat_template(msgs, tools=tools, add_generation_prompt=True, tokenize=False, enable_thinking=False)
        enc = tok(prompt, return_tensors="pt", add_special_tokens=False)
        with torch.no_grad():
            out = model.generate(**enc, max_new_tokens=MAX_NEW_TOKENS, do_sample=False, temperature=None, top_p=None, top_k=None,
                                 pad_token_id=tok.eos_token_id)
        return tok.decode(out[0, enc["input_ids"].shape[1]:], skip_special_tokens=True).strip()

    return generate


def run_model(model_id: str, tasks: list[dict], log=print) -> list[dict]:
    generate = hf_generator(model_id)
    runs = []
    for k, t in enumerate(tasks, 1):
        t0 = time.time()
        r = run_task(t, generate)
        r["seconds"] = round(time.time() - t0, 1)
        runs.append(r)
        log(f"[{k}/{len(tasks)}] {t['id']}: {len(r['steps'])} calls, {r['stop']}, {r['seconds']}s", flush=True)
    if tasks:  # repeat the first task to confirm the run is repeatable
        again = run_task(tasks[0], generate)
        runs[0]["repeat_identical"] = again["replies"] == runs[0]["replies"]
    return runs
