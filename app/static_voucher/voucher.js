/* AP Checkpoint-only features (front end only; same API as every other page):
   1. register filter by expected outcome  2. print the voucher / draft a vendor email from a verdict
   3. Control room "payment run": value cleared, held and stopped, from the invoice list */
{
  const $ = (s, r = document) => r.querySelector(s);
  const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const inr = v => new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 }).format(v || 0);

  // 1. filter the register
  const FILTERS = [["all", "All bills"], ["APPROVED", "Should clear"], ["HOLD", "Should be held"], ["STOP", "Should be stopped"]];
  const group = d => d === "APPROVED" ? "APPROVED" : d === "NEEDS_REVIEW" || d === "AWAITING_INFO" ? "HOLD" : "STOP";
  const bar = document.createElement("div");
  bar.className = "filterbar"; bar.setAttribute("role", "group"); bar.setAttribute("aria-label", "Show bills by expected outcome");
  bar.innerHTML = FILTERS.map(([k, t], i) => `<button type="button" data-f="${k}" aria-pressed="${i === 0}">${t}</button>`).join("");
  $("#samples").before(bar);
  bar.addEventListener("click", e => {
    const b = e.target.closest("button[data-f]"); if (!b) return;
    bar.querySelectorAll("button").forEach(x => x.setAttribute("aria-pressed", x === b));
    const f = b.dataset.f;
    document.querySelectorAll(".cases tbody").forEach(tb => {
      let shown = 0;
      tb.querySelectorAll("tr").forEach(tr => {
        const decs = [...tr.querySelectorAll(".dec")].map(d => (d.className.match(/d-(\w+)/) || [])[1]);
        if (!decs.length) return;  // the group heading row
        const ok = f === "all" || decs.some(d => group(d) === f);
        tr.hidden = !ok; shown += ok;
      });
      tb.hidden = !shown;
    });
  });

  // 2. actions on every verdict: print, and a ready-to-send email when the bill did not clear
  const addActions = card => {
    if (card.querySelector(".vactions")) return;
    const head = card.querySelector(".head")?.innerText.replace(/\s+/g, " ").trim() || "";
    const why = card.querySelector(".why")?.innerText.trim() || "";
    const fixes = [...card.querySelectorAll(".cols ul:not(.checks) li")].map(li => "- " + li.innerText.trim());
    const cleared = card.classList.contains("APPROVED");
    const subject = encodeURIComponent("Regarding your bill: " + head.replace(/^[^·]*·\s*/, ""));
    const body = encodeURIComponent(`Hello,\n\nWe could not clear your bill for payment yet.\n\n${why}\n\n${fixes.length ? "What would clear it:\n" + fixes.join("\n") + "\n\n" : ""}Thank you,\nAccounts payable`);
    const div = document.createElement("div"); div.className = "vactions";
    div.innerHTML = `<button type="button" class="btn" data-print>Print voucher</button>` +
      (cleared ? "" : `<a class="btn primary" href="mailto:?subject=${subject}&body=${body}">Draft email to supplier</a>`);
    card.querySelector(".why").after(div);
  };
  document.addEventListener("click", e => {
    if (!e.target.closest("[data-print]")) return;
    const doc = e.target.closest(".doc, dialog");
    document.querySelectorAll(".printing").forEach(x => x.classList.remove("printing"));
    doc?.classList.add("printing"); document.body.classList.add("print-one");
    window.print();
    document.body.classList.remove("print-one"); doc?.classList.remove("printing");
  });
  new MutationObserver(() => document.querySelectorAll(".card").forEach(addActions)).observe(document.body, { childList: true, subtree: true });

  // 3. payment run in the Control room
  const run = document.createElement("section");
  run.className = "payrun"; run.setAttribute("aria-label", "Payment run");
  $("#kpis").before(run);
  const drawRun = async () => {
    const inv = await (await fetch("/api/invoices")).json();
    const sum = keys => inv.filter(r => keys.includes(r.decision)).reduce((a, r) => (a.n++, a.v += +r.total || 0, a), { n: 0, v: 0 });
    const parts = [["Cleared for payment", sum(["APPROVED"]), "ok"], ["On hold", sum(["NEEDS_REVIEW", "AWAITING_INFO"]), "hold"],
      ["Stopped or already paid", sum(["BLOCKED", "DUPLICATE", "PROCESSING_FAILED"]), "stop"]];
    const total = parts.reduce((a, p) => a + p[1].v, 0) || 1;
    run.innerHTML = `<h2>This payment run</h2>
      <div class="runbar" role="img" aria-label="${parts.map(p => `${p[0]} ${inr(p[1].v)}`).join(", ")}">${parts.map(p => `<i class="${p[2]}" style="width:${p[1].v / total * 100}%"></i>`).join("")}</div>
      <dl class="runfig">${parts.map(p => `<div class="${p[2]}"><dt>${p[0]}</dt><dd>${inr(p[1].v)}</dd><dd class="cnt">${p[1].n} voucher${p[1].n === 1 ? "" : "s"}</dd></div>`).join("")}</dl>`;
  };
  let pending = false;
  new MutationObserver(() => { if (pending) return; pending = true; setTimeout(() => { pending = false; drawRun().catch(() => {}); }, 150); })
    .observe($("#kpis"), { childList: true });
}
