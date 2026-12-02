"use strict";
const $ = (s, r = document) => r.querySelector(s);
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const COPY = window.COPY || {};  // a page may bring its own wording; default text is the key
const L = t => (COPY.labels || {})[t] || t;
const STAGES = COPY.stages || [
  ["ingest", "Read the PDF"], ["extract", "Pull out the fields"], ["confidence", "Check reading confidence"],
  ["vendor", "Verify the vendor"], ["validation", "Check the maths & tax"], ["duplicates", "Look for duplicates"],
  ["po_match", "Match to purchase order"], ["decision", "Decide"]];
const STAGE_NAME = Object.fromEntries(STAGES);
const DEC = {
  APPROVED: "Approved", NEEDS_REVIEW: "Needs review", AWAITING_INFO: "Awaiting information",
  BLOCKED: "Blocked", DUPLICATE: "Duplicate", PROCESSING_FAILED: "Could not process", ...COPY.dec};
const ST = { PENDING: "Waiting", RUNNING: "Working...", PASS: "Passed", WARN: "Needs a look", FAIL: "Problem", ...COPY.st };
const ICON = { PENDING: "·", RUNNING: "●", PASS: "✓", WARN: "!", FAIL: "✕" };
const money = (v, cur = "INR") => v == null || v === "" || isNaN(+v) ? "-" :
  new Intl.NumberFormat("en-IN", { style: "currency", currency: cur || "INR", maximumFractionDigits: 2 }).format(+v);
const nice = s => String(s || "").replace(/_/g, " ").replace(/^./, c => c.toUpperCase());
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function api(url, opt) {
  const r = await fetch(url, opt);
  if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail || m; } catch (e) {} throw new Error(m); }
  return r.json();
}

/* ---------- routing ---------- */
function route() {
  const v = location.hash === "#dashboard" ? "dashboard" : "live";
  for (const n of ["live", "dashboard"]) {
    $("#view-" + n).hidden = n !== v;
    const t = $("#tab-" + n); n === v ? t.setAttribute("aria-current", "page") : t.removeAttribute("aria-current");
  }
  if (v === "dashboard") loadDash();
}
addEventListener("hashchange", route);

/* ---------- decision card (shared by live run and history) ---------- */
function codes(t) {
  const s = new Set((t.findings || []).filter(f => f.status === "FAIL" || f.status === "WARN").map(f => f.code));
  return [...s];
}
function fixText(f) { return typeof f === "string" ? f : f && (f.message || f.fix || f.text || f.action) || JSON.stringify(f); }
function card(t, dec, meta = {}) {
  dec = dec || t.decision;
  const cur = (t.fields && t.fields.currency && t.fields.currency.value) || "INR";
  const fields = Object.entries(t.fields || {}).filter(([, f]) => f.value !== null && f.value !== undefined && f.value !== "");
  const po = t.po, net = t.net_amount != null ? +t.net_amount : null;
  let poBox = `<p class="quote">${L("No purchase order was matched to this invoice.")}</p>`;
  if (po) {
    const over = net != null ? net - po.remaining : null;
    poBox = `<table><tbody>
      <tr><th scope="row">${L("Purchase order")}</th><td class="n">${esc(po.po_id)}${t.po_match_type ? ` <small>(${esc(nice(t.po_match_type))})</small>` : ""}</td></tr>
      <tr><th scope="row">${L("PO amount")}</th><td class="n">${money(po.amount, cur)}</td></tr>
      <tr><th scope="row">${L("Already approved against it")}</th><td class="n">${money(po.committed, cur)}</td></tr>
      <tr><th scope="row">${L("Remaining before this invoice")}</th><td class="n">${money(po.remaining, cur)}</td></tr>
      <tr><th scope="row">${L("This invoice (before tax)")}</th><td class="n">${money(net, cur)}</td></tr>
      <tr><th scope="row">${L("Over / under")}</th><td class="n ${over > 0 ? "low" : ""}">${over == null ? "-" : over > 0 ? L("Over by ") + money(over, cur) : Math.abs(over) < 0.005 ? L("Exactly the remaining amount") : L("Under by ") + money(-over, cur)}</td></tr></tbody></table>`;
  }
  const checks = (t.stages || []).map(s => `<li><span class="f-${s.status}">${ICON[s.status] || ""} ${ST[s.status] || s.status}</span> - ${esc(STAGE_NAME[s.stage] || s.stage)}</li>`).join("");
  const cs = codes(t);
  return `<article class="card ${esc(dec)}" aria-label="Decision">
    <div class="head"><span class="badge ${esc(dec)}">${esc(DEC[dec] || dec)}</span>
      <span>${esc(t.vendor ? t.vendor.name : L("Vendor not recognised"))} &middot; ${esc((t.fields.invoice_number || {}).value || L("no invoice number"))} &middot; <strong>${money((t.fields.total || {}).value, cur)}</strong></span></div>
    <p class="why">${esc(t.explanation)}</p>
    ${meta.note || ""}
    <div class="cols"><div>
      ${t.route_to ? `<h3>${L("Who acts next")}</h3><p>${esc(nice(t.route_to))}</p>` : ""}
      ${(t.fixes || []).length ? `<h3>${L("Recommended fix")}</h3><ul>${t.fixes.map(f => `<li>${esc(fixText(f))}</li>`).join("")}</ul>` : ""}
      ${cs.length ? `<h3>${L("Reason codes")}</h3><p>${cs.map(c => `<span class="pill bad">${esc(c)}</span>`).join("")}</p>` : `<p><span class="pill ok">${L("No issues found")}</span></p>`}
      <h3>${L("Checks performed")}</h3><ul class="checks">${checks}</ul>
    </div><div class="box"><h3>${L("Purchase order comparison")}</h3>${poBox}</div></div>
    <h3 style="margin-top:1rem">${L("What we read from the invoice")}</h3>
    <div class="scroll"><table><thead><tr><th>${L("Field")}</th><th>${L("Value")}</th><th>${L("Source in document")}</th><th class="n">${L("Confidence")}</th></tr></thead><tbody>
    ${fields.map(([k, f]) => `<tr><th scope="row">${esc(nice(k))}</th><td>${esc(Array.isArray(f.value) ? f.value.join(", ") : f.value)}</td>
      <td class="quote">${esc(f.quote || "")}${f.page ? ` <small>(page ${+f.page})</small>` : ""}</td>
      <td class="n ${f.conf != null && f.conf < .8 ? "low" : ""}">${f.conf == null ? "-" : Math.round(f.conf * 100) + "%"}${f.conf != null && f.conf < .8 ? " (low)" : ""}</td></tr>`).join("") || `<tr><td colspan="4">${L("Nothing could be read.")}</td></tr>`}
    </tbody></table></div></article>`;
}

/* ---------- live run ---------- */
const pipe = () => encodeURIComponent($("#pipe")?.value || "");
api("/api/pipelines").then(p => {
  $("#pipe").innerHTML = p.options.map(o => `<option value="${esc(o.id)}"${o.id === p.default ? " selected" : ""}>${esc(o.label)}</option>`).join("");
  if (p.options.length === 1) $(".pipe").innerHTML = `<span class="pipeused">Pipeline: ${esc(p.options[0].label)}</span>`;
}).catch(() => {});
let es = null, runToken = 0;
async function loadSamples() {
  const list = await api("/api/samples");
  if (window.SAMPLE_INFO) return renderSampleCards(list);
  const groups = [["Happy path", s => !s.edge && /^(Happy|Amount)/.test(s.scenario)], ["EC1 - invoice without a PO number", s => s.edge === "EC1"],
    ["EC2 - PO budget used up", s => s.edge === "EC2"], ["EC3 - duplicates and revisions", s => s.edge === "EC3"],
    ["EC4 - bundle pricing and tax", s => s.edge === "EC4"], ["Unseen real-world layouts (external benchmark, vendors not in our master)", s => s.edge === "REAL"],
    ["Other controls", () => true]];
  const used = new Set(); let html = "";
  for (const [title, test] of groups) {
    const items = list.filter(s => !used.has(s.file) && test(s)); items.forEach(s => used.add(s.file));
    if (!items.length) continue;
    html += `<div class="sgroup"><h3>${esc(title)}</h3>${items.map(s =>
      `<span class="sample"><button data-file="${esc(s.file)}" title="${esc(s.scenario)}">${esc(s.file.replace(/^\d+_|\.pdf$/g, "").replace(/_/g, " "))}<small>${esc(s.scenario)}</small></button></span>`).join("")}</div>`;
  }
  $("#samples").innerHTML = html;
}
/* alternate picker (AP Checkpoint page): plain-English cards with the expected outcome, and a featured demo path */
function renderSampleCards(list) {
  const info = window.SAMPLE_INFO, byFile = Object.fromEntries(list.map(s => [s.file, s]));
  const cardHtml = (f, n) => {
    const s = byFile[f], i = info[f]; if (!s || !i) return "";
    const exp = s.expected.map(d => `<span class="dec d-${esc(d)}">${esc(DEC[d] || d)}</span>`).join(" ");
    return `<button class="scard" data-file="${esc(f)}">${n ? `<span class="snum">${n}</span>` : ""}<span class="stitle">${esc(i[0])}</span>
      <span class="sdesc">${esc(i[1])}</span><span class="sexp">Expected: ${exp}</span></button>`;
  };
  if (window.SAMPLE_STYLE === "table") {  // ledger rows: case, what it shows, expected outcome in the margin
    const row = (f, n) => { const s = byFile[f], i = info[f]; if (!s || !i) return "";
      return `<tr><td class="cn">${n || ""}</td><td><button class="case" data-file="${esc(f)}">${esc(i[0])}</button><span class="sdesc">${esc(i[1])}</span></td>
        <td class="ce">${s.expected.map(d => `<span class="dec d-${esc(d)}">${esc(DEC[d] || d)}</span>`).join(" ")}</td></tr>`; };
    let t = `<table class="cases"><thead><tr><th class="cn">#</th><th>${L("Case")}</th><th class="ce">${L("Expected")}</th></tr></thead>
      <tbody class="feat"><tr><th colspan="3" class="grp">${L("Start here: the 4-step demo")}</th></tr>${(window.FEATURED || []).map((f, k) => row(f, k + 1)).join("")}</tbody>`;
    for (const [title, files] of window.SAMPLE_GROUPS || [])
      t += `<tbody><tr><th colspan="3" class="grp">${esc(title)}</th></tr>${files.map(f => row(f)).join("")}</tbody>`;
    $("#samples").innerHTML = t + "</table>";
    return;
  }
  let html = `<h3 class="sh">Start here: the 4-step demo</h3><div class="sgrid featured">${(window.FEATURED || []).map((f, k) => cardHtml(f, k + 1)).join("")}</div>`;
  for (const [title, files] of window.SAMPLE_GROUPS || [])
    html += `<h3 class="sh">${esc(title)}</h3><div class="sgrid">${files.map(f => cardHtml(f)).join("")}</div>`;
  $("#samples").innerHTML = html;
}
$("#samples").addEventListener("click", e => {
  const b = e.target.closest("button[data-file]"); if (b) start(api(`/api/samples/${encodeURIComponent(b.dataset.file)}/run?pipeline=${pipe()}`, { method: "POST" }));
});
const drop = $("#drop"), fileIn = $("#file");
drop.onclick = () => fileIn.click();
drop.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fileIn.click(); } };
drop.ondragover = e => { e.preventDefault(); drop.classList.add("over"); };
drop.ondragleave = () => drop.classList.remove("over");
drop.ondrop = e => { e.preventDefault(); drop.classList.remove("over"); if (e.dataTransfer.files[0]) upload(e.dataTransfer.files[0]); };
fileIn.onchange = () => { if (fileIn.files[0]) upload(fileIn.files[0]); fileIn.value = ""; };
function upload(f) {
  const fd = new FormData(); fd.append("file", f);
  start(api(`/api/runs?pipeline=${pipe()}`, { method: "POST", body: fd }));
}
function docBlock(i) {
  const d = document.createElement("section"); d.className = "doc"; d.id = "doc" + i;
  d.innerHTML = `<h2>Invoice ${i + 1}</h2><ol class="stepper">${STAGES.map(([k, n]) =>
    `<li class="step PENDING" data-stage="${k}"><span class="ic" aria-hidden="true">${ICON.PENDING}</span><span>${esc(n)}</span><span class="st">${ST.PENDING}</span></li>`).join("")}</ol><div class="out"></div>`;
  $("#docs").appendChild(d); return d;
}
function setStep(i, e) {
  const li = $(`#doc${i} .step[data-stage="${e.stage}"]`); if (!li) return;
  li.className = "step " + e.status;
  $(".ic", li).textContent = ICON[e.status];
  $(".st", li).innerHTML = `${ST[e.status]}${e.ms != null ? `<span class="ms">${Math.round(e.ms)} ms</span>` : ""}`;
  li.querySelector("details")?.remove();
  const fs = (e.findings || []).filter(f => f.message);
  if (fs.length) li.insertAdjacentHTML("beforeend", `<details${e.status === "FAIL" || e.status === "WARN" ? " open" : ""}><summary>${fs.length} finding${fs.length > 1 ? "s" : ""}</summary><ul>${
    fs.map(f => `<li><span class="f-${f.status}">${esc(f.status)}</span> <code>${esc(f.code)}</code> ${esc(f.message)}</li>`).join("")}</ul></details>`);
  $("#sr").textContent = `${STAGE_NAME[e.stage]}: ${ST[e.status]}`;
}
async function start(p) {
  const token = ++runToken; if (es) es.close();
  const msg = $("#runmsg"); msg.hidden = true;
  let run;
  try { run = await p; } catch (err) { msg.textContent = err.message; msg.hidden = false; return; }
  $("#run").hidden = false; $("#docs").innerHTML = ""; $("#pages").innerHTML = "";
  document.body.classList.add("has-run"); const box = $(".samples-box"); if (box) box.open = false;
  for (let n = 0; n < run.pages; n++) $("#pages").insertAdjacentHTML("beforeend", `<img src="/api/files/${run.run_id}/page/${n}.png" alt="${esc(run.name)}, page ${n + 1}" loading="lazy">`);
  if (!run.pages) $("#pages").textContent = L("This file could not be previewed.");
  docBlock(0); $("#run").scrollIntoView({ behavior: "smooth" });
  if (run.pipeline) $("#docs").insertAdjacentHTML("afterbegin", `<p class="pipeused">Pipeline: ${esc(run.pipeline)}</p>`);
  const queue = []; let done = false;
  es = new EventSource(`/api/runs/${run.run_id}/events`);
  es.onmessage = m => { const e = JSON.parse(m.data); queue.push(e); if (e.type === "run_complete") { done = true; es.close(); } };
  es.onerror = () => { if (!done) setTimeout(() => {}, 0); };
  while (token === runToken && !(done && !queue.length)) {
    const e = queue.shift(); if (!e) { await sleep(60); continue; }
    if (e.type === "document" && e.doc > 0 && !$("#doc" + e.doc)) docBlock(e.doc);
    else if (e.type === "stage") { if (!$("#doc" + e.doc)) docBlock(e.doc); setStep(e.doc, e); await sleep(e.status === "RUNNING" ? 450 : 250); }
    else if (e.type === "result") {
      $(`#doc${e.doc} .out`).innerHTML = card(e.trace, e.trace.decision);
      $("#sr").textContent = L("Decision: ") + (DEC[e.trace.decision] || e.trace.decision);
    } else if (e.type === "error") { msg.textContent = e.message; msg.hidden = false; }
  }
}

/* ---------- dashboard ---------- */
let INV = [], loaded = false;
async function loadDash() {
  const [stats, inv, pos] = await Promise.all([api("/api/stats"), api("/api/invoices"), api("/api/pos")]);
  INV = inv;
  const k = (b, l) => `<div class="kpi"><b>${b}</b><span>${l}</span></div>`, bd = stats.by_decision;
  $("#kpis").innerHTML = k(stats.processed, L("Invoices processed")) + k(stats.touchless_pct + "%", L("Approved with no human touch")) +
    k((bd.NEEDS_REVIEW || 0) + (bd.AWAITING_INFO || 0), L("Held for a person")) + k(bd.BLOCKED || 0, L("Blocked")) +
    k(stats.duplicates_prevented, L("Duplicates stopped")) + k(money(stats.value_protected), L("Value kept from risky payment"));
  const a = $("#audit"); a.textContent = stats.audit_valid ? L("Audit trail intact ✓") : L("Audit trail BROKEN ✕"); a.className = "pill " + (stats.audit_valid ? "ok" : "bad");
  renderQueue(); renderPOs(pos);
  if (!loaded) {
    loaded = true;
    $("#f-dec").insertAdjacentHTML("beforeend", Object.entries(DEC).map(([k, v]) => `<option value="${k}">${v}</option>`).join(""));
    ["f-dec", "f-ven", "f-q"].forEach(id => $("#" + id).addEventListener("input", renderHist));
  }
  const vs = [...new Set(inv.map(r => r.vendor))].sort(), cur = $("#f-ven").value;
  $("#f-ven").innerHTML = '<option value="">All</option>' + vs.map(v => `<option${v === cur ? " selected" : ""}>${esc(v)}</option>`).join("");
  renderHist();
}
function renderHist() {
  const d = $("#f-dec").value, v = $("#f-ven").value, q = $("#f-q").value.toLowerCase();
  const rows = INV.filter(r => (!d || r.decision === d) && (!v || r.vendor === v) &&
    (!q || [r.invoice_number, r.po_id, r.vendor, r.explanation, r.file_name].join(" ").toLowerCase().includes(q)));
  $("#hist").innerHTML = `<thead><tr><th>${L("When")}</th><th>${L("Outcome")}</th><th>${L("Vendor")}</th><th>${L("Invoice")}</th><th>${L("PO")}</th><th class="n">${L("Net")}</th><th class="n">${L("Total")}</th><th>${L("Why")}</th></tr></thead><tbody>${
    rows.map(r => `<tr class="click" tabindex="0" data-id="${r.id}"><td>${esc((r.created_at || "").slice(0, 16))}${r.seed ? " <small>(history)</small>" : ""}</td>
    <td><span class="badge ${r.decision}" style="font-size:.75rem;padding:.1rem .5rem">${esc(DEC[r.decision] || r.decision)}</span></td>
    <td>${esc(r.vendor)}</td><td>${esc(r.invoice_number || "-")}</td><td>${esc(r.po_id || "-")}</td>
    <td class="n">${money(r.net, r.currency)}</td><td class="n">${money(r.total, r.currency)}</td><td>${esc((r.explanation || "").slice(0, 110))}</td></tr>`).join("") || `<tr><td colspan="8">${L("No invoices match.")}</td></tr>`}</tbody>`;
}
$("#hist").addEventListener("click", e => { const tr = e.target.closest("tr[data-id]"); if (tr) openDetail(tr.dataset.id); });
$("#hist").addEventListener("keydown", e => { if (e.key === "Enter") { const tr = e.target.closest("tr[data-id]"); if (tr) openDetail(tr.dataset.id); } });
async function openDetail(id) {
  const r = await api("/api/invoices/" + id), dlg = $("#detail");
  $("#dbody").innerHTML = r.trace ? card(r.trace, r.decision, { note: r.decision !== r.trace.decision ? `<p class="pill">Decision changed after human review (originally ${esc(DEC[r.trace.decision])}).</p>` : "" })
    : `<h2>${esc(r.vendor)} ${esc(r.invoice_number || "")}</h2><p><span class="badge ${r.decision}">${esc(DEC[r.decision])}</span></p><p>This is a pre-loaded history record, so no step-by-step trace was stored.</p>`;
  dlg.showModal();
}
$("#dclose").onclick = () => $("#detail").close();
$("#detail").addEventListener("click", e => { if (e.target === e.currentTarget) e.currentTarget.close(); });
function renderPOs(pos) {
  $("#potable").innerHTML = `<thead><tr><th>${L("PO")}</th><th>${L("Status")}</th><th>${L("Usage")}</th><th class="n">${L("Amount")}</th><th class="n">${L("Remaining")}</th><th>${L("Invoices")}</th></tr></thead><tbody>${pos.map(p => {
    const a = +p.amount, c = +p.committed / a * 100, h = +p.held / a * 100, over = c + h > 100;
    return `<tr><td title="${esc(p.description)}">${esc(p.po_id)}</td><td>${esc(nice(p.status))}</td>
      <td><div class="bar${+p.remaining < 0 ? " over" : ""}" role="img" aria-label="${Math.round(c)}% approved, ${Math.round(h)}% on hold"><i class="c" style="width:${Math.min(c, 100)}%"></i><i class="h" style="width:${Math.max(0, Math.min(h, 100 - c))}%"></i></div></td>
      <td class="n">${money(p.amount, p.currency)}</td><td class="n ${+p.remaining < 0 ? "low" : ""}">${money(p.remaining, p.currency)}${over ? " (over)" : ""}</td>
      <td>${p.invoices.map(i => `${esc(i.invoice_number)} <small>${esc(DEC[i.decision] || i.decision)}</small>`).join("<br>") || "-"}</td></tr>`;
  }).join("")}</tbody>`;
}
function renderQueue() {
  const q = INV.filter(r => r.decision === "NEEDS_REVIEW" || r.decision === "AWAITING_INFO");
  $("#qcount").textContent = `(${q.length})`;
  $("#queue").innerHTML = q.map(r => `<div class="qitem" data-id="${r.id}">
    <span class="badge ${r.decision}" style="font-size:.75rem;padding:.1rem .5rem">${esc(DEC[r.decision])}</span>
    <strong>${esc(r.vendor)}</strong> ${esc(r.invoice_number || "")} ${money(r.total, r.currency)}
    <div>${esc(r.explanation)}</div><button class="btn ghost" data-open="${r.id}">${L("View details")}</button>
    <form><label class="sr-only" for="n${r.id}">Note (required)</label><input id="n${r.id}" type="text" placeholder="${L("Reason for your decision (required)")}">
      <button class="btn primary" data-act="APPROVED">${L("Approve")}</button><button class="btn danger" data-act="BLOCKED">${L("Block")}</button></form>
    <div class="qerr" role="alert"></div></div>`).join("") || `<p>${L("Nothing is waiting. Run a sample that needs review to see it here.")}</p>`;
}
$("#queue").addEventListener("click", async e => {
  const o = e.target.closest("[data-open]"); if (o) return openDetail(o.dataset.open);
  const b = e.target.closest("[data-act]"); if (!b) return;
  e.preventDefault();
  const item = b.closest(".qitem"), note = $("input", item).value.trim(), err = $(".qerr", item);
  if (!note) { err.textContent = L("Please enter a note explaining your decision."); $("input", item).focus(); return; }
  try {
    await api(`/api/invoices/${item.dataset.id}/override`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: b.dataset.act, actor: "ap_reviewer", note }) });
    loadDash();
  } catch (x) { err.textContent = x.message; }
});
$("#queue").addEventListener("submit", e => e.preventDefault());
$("#reset").onclick = async () => {
  if (!confirm(L("Reset all demo data to its starting state?"))) return;
  await api("/api/reset", { method: "POST" }); loadDash();
};

loadSamples().catch(() => { $("#samples").textContent = "Could not load samples."; });
route();
