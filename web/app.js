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

// The run drawn as a staircase: one stair per step, then the answer. Stairs with a problem are red and sink.
function stairs(d) {
  const bad = new Set(d.problems.map((p) => p.step)), n = d.steps.length + 1;
  const cut = (s) => (s.length > 24 ? "Unknown tool" : s);
  // Stairs under the headline stay low; the ones to its right climb.
  const height = (k) => { const x = k / n, top = (n - 1) / n; return Math.round(x < 0.62 ? 112 + 130 * (x / 0.62) : 242 + 344 * ((x - 0.62) / (top - 0.62))); };
  $("#stairs").innerHTML = d.steps.map((s, k) => `<div class="stair${bad.has(k + 1) ? " bad" : ""}" style="--n:${n};--i:${k + 1};--h:${height(k)}px"><b>${k + 1}</b><span>${esc(cut(TOOL[s.tool] || s.tool))}</span></div>`).join("") +
    `<div class="stair end" style="--n:${n};--i:${n};--h:586px"><span>Right answer</span><strong>${d.passed ? "Pass" : "Fail"}</strong></div>`;
}

function showDemo(demos, k) {
  const d = demos[k];
  stairs(d);
  $("#tabs").innerHTML = demos.map((x, j) => `<button type="button" data-k="${j}" aria-pressed="${j === k}">${esc(x.title)}</button>`).join("");
  $("#demo-run").innerHTML = `<div class="panel">${runHtml(d.message, d, d.expected)}</div>`;
  $("#demo-verdicts").innerHTML = `<div class="panel"><h3>What each check says</h3>${Object.entries(d.verdicts).map(([n, ok]) => `<div class="verdict"><span>${esc(n)}</span>${word(ok)}</div>`).join("")}</div>`;
}

function setupGraders(st) {
  const g = Object.entries(st.graders);
  $("#graders-sub").textContent = `Each check marked ${st.planted} runs with one planted mistake but a correct final answer, and ${st.valid} correct runs done in different ways. A good check fails all of the first group and none of the second.`;
  const row = (label, k, n, cls) => `<div class="gbar"><span>${label}</span><div class="track"><div class="fill ${cls}" style="width:${(100 * k) / n}%"></div></div><b>${k} of ${n}</b></div>`;
  $("#graders-bars").innerHTML = g.map(([n, x]) => `<div class="grader${n === "Stepgrade" ? " us" : ""}"><h3>${esc(n)}</h3><div>${row("Mistakes caught", x.caught, st.planted, "")}${row("Good runs wrongly failed", x.false_alarms, st.valid, "red")}</div></div>`).join("");
  $("#mistakes-table").innerHTML = `<thead><tr><th scope="col">Planted mistake</th>${g.map(([n]) => `<th scope="col" class="n">${esc(n)}</th>`).join("")}</tr></thead><tbody>${
    Object.keys(g[0][1].by_mistake).map((m) => `<tr><th scope="row">${esc(m)}</th>${g.map(([, x]) => { const [c, n] = x.by_mistake[m]; return `<td class="n ${c === n ? "yes" : "no"}">${c === n ? "Caught" : c ? `${c} of ${n}` : "Missed"}</td>`; }).join("")}</tr>`).join("")}</tbody>`;
}

function setupAgents(d) {
  if (!d.models.length) {
    $("#agents-sub").textContent = "The first agents are still running. Their results appear here when they finish.";
    return;
  }
  const total = d.models[0].runs;
  const sum = (k) => d.models.reduce((t, m) => t + m[k], 0);
  $("#agents-h").textContent = `${sum("hidden_failures")} of ${sum("answer_ok")} right answers hid wrong steps`;
  $("#agents-sub").textContent = `Free Qwen models handled the same ${total} customer requests, with the bank's procedure written in their instructions. An answer-only check would accept every red run.`;
  const seg = (k, label, cls) => (k ? `<div class="seg ${cls}" style="flex-grow:${k}"><b>${k}</b><span>${label}</span></div>` : "");
  const rules = [...new Set(d.models.flatMap((m) => Object.keys(m.rules_broken)))].map((r) => [r, d.models.map((m) => m.rules_broken[r] || 0)])
    .sort((a, b) => b[1].reduce((x, y) => x + y) - a[1].reduce((x, y) => x + y));
  $("#agents-body").innerHTML = d.models.map((m) => `<div class="agent"><h3>${esc(m.name)}</h3><div class="segs">${seg(m.passed, "passed every check", "pass")}${seg(m.hidden_failures, "right answer, wrong steps", "hid")}${seg(m.runs - m.answer_ok, "wrong answer", "wrong")}</div></div>`).join("") +
    `<h3>What went wrong</h3><p class="sub">Number of runs, out of ${total}, with each problem. One run can have several.</p><div class="scroll" tabindex="0" role="region" aria-label="Problems by agent"><table><thead><tr><th scope="col">Problem</th>${d.models.map((m) => `<th scope="col" class="n">${esc(m.name)}</th>`).join("")}</tr></thead><tbody>${
      rules.map(([r, c]) => `<tr><th scope="row">${esc(d.rules[r])}</th>${c.map((x) => `<td class="n">${x}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

function setupBrowse(d) {
  $("#browse-status").hidden = true;
  $("#browse-body").hidden = false;
  $("#f-model").innerHTML += d.models.map((m) => `<option>${esc(m.name)}</option>`).join("");
  $("#f-kind").innerHTML += Object.entries(d.kinds).map(([k, n]) => `<option value="${k}">${esc(n)}</option>`).join("");
  const label = (r) => (r.passed ? '<span class="chip ok-t">Passed</span>' : `<span class="chip bad-t">${r.answer_ok ? "Right answer, wrong steps" : "Wrong answer"}</span>`);
  const test = { "": () => true, hidden: (r) => r.answer_ok && !r.passed, pass: (r) => r.passed, wrong: (r) => !r.answer_ok };
  let shown = 10;
  const render = () => {
    const list = d.runs.filter((r) => (!$("#f-model").value || r.model === $("#f-model").value) && (!$("#f-kind").value || d.tasks[r.task].kind === $("#f-kind").value) && test[$("#f-res").value](r));
    $("#count").textContent = `${list.length} run${list.length === 1 ? "" : "s"}`;
    $("#runs").innerHTML = list.slice(0, shown).map((r) => { const t = d.tasks[r.task]; return `<details class="run"><summary><span><strong>${esc(d.kinds[t.kind])}</strong>, ${esc(r.model)}</span>${label(r)}</summary><div class="in">${runHtml(t.message, r, t.expected)}</div></details>`; }).join("");
    $("#more").hidden = list.length <= shown;
  };
  ["#f-model", "#f-kind", "#f-res"].forEach((s) => $(s).addEventListener("change", () => { shown = 10; render(); }));
  $("#more").onclick = () => { shown += 10; render(); };
  render();
}

// Everything above the run browser is already in index.html (scripts/prerender.mjs puts it there with the functions above).
// Only the full list of runs is fetched, so a slow or blocked request cannot leave the page empty.
function loadRuns() {
  const status = $("#browse-status");
  status.textContent = "Loading the runs…";
  fetch("data/site.json").then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); }).then(setupBrowse).catch((e) => {
    console.error(e);
    status.innerHTML = 'The list of runs did not load. <button class="btn" type="button">Try again</button>';
    status.querySelector("button").onclick = loadRuns;
  });
}

if (typeof window !== "undefined") {
  const demos = JSON.parse($("#demo-data").textContent);
  $("#tabs").onclick = (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    showDemo(demos, +b.dataset.k);
    $(`#tabs [data-k="${b.dataset.k}"]`).focus({ preventScroll: true });
  };
  loadRuns();
}
