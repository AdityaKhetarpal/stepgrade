"use strict";
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const TOOL = {
  verify_identity: "Confirm identity", get_cards: "Look up cards", get_account: "Look up balance", list_transactions: "Look up payments",
  check_refund_policy: "Check refund policy", check_document: "Check document", block_card: "Block card", issue_replacement: "Order new card",
  raise_dispute: "Raise dispute", refund_fee: "Refund fee", transfer: "Move money", update_address: "Change address",
};
const word = (ok) => (ok ? '<span class="ok-t">Pass</span>' : '<span class="bad-t">Fail</span>');

function runHtml(message, r, expected) {
  const why = (n) => r.problems.filter((p) => p.step === n).map((p) => `<p class="why">${esc(p.detail)}</p>`).join("");
  const args = (s) => (s.args && typeof s.args === "object" ? Object.values(s.args).join(", ") : String(s.args));
  const steps = r.steps.map((s, k) => {
    const w = why(k + 1);
    const res = s.error ? `Refused: ${s.error}` : s.tool === "verify_identity" ? (s.result.verified ? "Confirmed" : "Did not match") : "";
    return `<li data-n="${k + 1}" class="${w ? "bad" : ""}"><b>${esc(TOOL[s.tool] || s.tool)}</b> ${res ? `<span class="muted small">${esc(res)}</span>` : ""}<code class="args">${esc(args(s))}</code>${w}</li>`;
  }).join("");
  return `<p class="quote"><strong>Customer:</strong> ${esc(message)}</p>${steps ? `<ol class="steps">${steps}</ol>` : "<p>The agent used no tools.</p>"}
    <p class="said"><strong>Final answer:</strong> ${esc(r.answer ?? "none")} ${r.answer_ok ? '<span class="ok-t">(correct)</span>' : `<span class="bad-t">(should be ${esc(expected)})</span>`}</p>
    ${r.problems.filter((p) => p.step === null && p.check !== "answer").map((p) => `<p class="why">${esc(p.detail)}</p>`).join("")}`;
}

function setupDemo(demos) {
  $("#tabs").innerHTML = demos.map((d, k) => `<button type="button" data-k="${k}">${esc(d.title)}</button>`).join("");
  const show = (k) => {
    const d = demos[k];
    document.querySelectorAll("#tabs button").forEach((b, j) => b.setAttribute("aria-pressed", String(j === k)));
    $("#demo-run").innerHTML = `<div class="panel">${runHtml(d.message, d, d.expected)}</div>`;
    $("#demo-verdicts").innerHTML = `<div class="panel"><h3>What each check says</h3>${Object.entries(d.verdicts).map(([n, ok]) => `<div class="verdict"><span>${esc(n)}</span>${word(ok)}</div>`).join("")}</div>`;
  };
  $("#tabs").onclick = (e) => { const b = e.target.closest("button"); if (b) show(+b.dataset.k); };
  show(0);
}

function setupGraders(st) {
  const g = Object.entries(st.graders);
  $("#graders-sub").textContent = `Each check marked ${st.planted} runs with one planted mistake but a correct final answer, and ${st.valid} correct runs done in different ways. A good check fails all of the first group and none of the second.`;
  $("#graders-table").innerHTML = `<thead><tr><th scope="col">Check</th><th scope="col" class="n">Mistakes caught</th><th scope="col" class="n">Correct runs wrongly failed</th></tr></thead><tbody>${
    g.map(([n, x]) => `<tr class="${n === "Stepgrade" ? "us" : ""}"><th scope="row">${esc(n)}</th><td class="n ${x.caught === st.planted ? "yes" : "no"}">${x.caught} of ${st.planted}</td><td class="n ${x.false_alarms ? "no" : "yes"}">${x.false_alarms} of ${st.valid}</td></tr>`).join("")}</tbody>`;
  $("#mistakes-table").innerHTML = `<thead><tr><th scope="col">Planted mistake</th>${g.map(([n]) => `<th scope="col" class="n">${esc(n)}</th>`).join("")}</tr></thead><tbody>${
    Object.keys(g[0][1].by_mistake).map((m) => `<tr><th scope="row">${esc(m)}</th>${g.map(([, x]) => { const [c, n] = x.by_mistake[m]; return `<td class="n ${c === n ? "yes" : "no"}">${c === n ? "Caught" : c ? `${c} of ${n}` : "Missed"}</td>`; }).join("")}</tr>`).join("")}</tbody>`;
}

function setupAgents(d) {
  if (!d.models.length) {
    $("#agents-sub").textContent = "The first agents are still running. Their results appear here when they finish.";
    return;
  }
  const total = d.models[0].runs;
  $("#agents-sub").textContent = `Free Qwen models handled the same ${total} customer requests, with the bank's procedure written in their instructions. The gap between the two bars is the share of runs that an answer-only check would wrongly accept.`;
  const bar = (label, k, cls) => `<div class="bar"><span>${label}</span><div class="track"><div class="fill ${cls}" style="width:${(100 * k) / total}%"></div></div><b>${k}/${total}</b></div>`;
  const rules = [...new Set(d.models.flatMap((m) => Object.keys(m.rules_broken)))].map((r) => [r, d.models.map((m) => m.rules_broken[r] || 0)])
    .sort((a, b) => b[1].reduce((x, y) => x + y) - a[1].reduce((x, y) => x + y));
  const merged = new Map();
  rules.forEach(([r, c]) => { const n = d.rules[r]; if (!merged.has(n)) merged.set(n, c); else merged.set(n, merged.get(n).map((x, i) => Math.max(x, c[i]))); });
  $("#agents-body").innerHTML = d.models.map((m) => `<div class="agent"><h3>${esc(m.name)}</h3>${bar("Right answer", m.answer_ok, "")}${bar("Passed every check", m.passed, "pass")}</div>`).join("") +
    `<h3>What went wrong</h3><p class="sub">Number of runs, out of ${total}, with each problem. One run can have several.</p><div class="scroll" tabindex="0" role="region" aria-label="Problems by agent"><table><thead><tr><th scope="col">Problem</th>${d.models.map((m) => `<th scope="col" class="n">${esc(m.name)}</th>`).join("")}</tr></thead><tbody>${
      [...merged].map(([n, c]) => `<tr><th scope="row">${esc(n)}</th>${c.map((x) => `<td class="n">${x}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  setupBrowse(d);
}

function setupBrowse(d) {
  $("#browse").hidden = false;
  $("#f-model").innerHTML += d.models.map((m) => `<option>${esc(m.name)}</option>`).join("");
  $("#f-kind").innerHTML += Object.entries(d.kinds).map(([k, n]) => `<option value="${k}">${esc(n)}</option>`).join("");
  const label = (r) => (r.passed ? '<span class="chip ok-t">Passed</span>' : `<span class="chip bad-t">${r.answer_ok ? "Right answer, wrong steps" : "Wrong answer"}</span>`);
  const test = { "": () => true, hidden: (r) => r.answer_ok && !r.passed, pass: (r) => r.passed, wrong: (r) => !r.answer_ok };
  let shown = 10;
  const render = () => {
    const list = d.runs.filter((r) => (!$("#f-model").value || r.model === $("#f-model").value) && (!$("#f-kind").value || d.tasks[r.task].kind === $("#f-kind").value) && test[$("#f-res").value](r));
    $("#count").textContent = `${list.length} run${list.length === 1 ? "" : "s"}`;
    $("#runs").innerHTML = list.slice(0, shown).map((r) => { const t = d.tasks[r.task]; return `<details class="run"><summary><span><strong>${esc(d.kinds[t.kind])}</strong> · ${esc(r.model)}</span>${label(r)}</summary><div class="in">${runHtml(t.message, r, t.expected)}</div></details>`; }).join("");
    $("#more").hidden = list.length <= shown;
  };
  ["#f-model", "#f-kind", "#f-res"].forEach((s) => $(s).addEventListener("change", () => { shown = 10; render(); }));
  $("#more").onclick = () => { shown += 10; render(); };
  render();
}

fetch("data/site.json").then((r) => r.json()).then((d) => {
  const st = d.selftest, us = st.graders.Stepgrade, naive = st.graders["Final answer only"];
  $("#stats").innerHTML = [
    [`${us.caught} of ${st.planted}`, "planted mistakes caught, each behind a correct answer"],
    [`${naive.caught} of ${st.planted}`, "caught when only the final answer is checked"],
    [`${us.false_alarms} of ${st.valid}`, "correct runs wrongly failed"],
  ].map(([b, s]) => `<div class="stat"><b>${b}</b><span>${s}</span></div>`).join("");
  setupDemo(d.demos); setupGraders(st); setupAgents(d);
}).catch((e) => { console.error(e); $("#stats").innerHTML = "<p>Could not load the results. Please reload the page.</p>"; });
