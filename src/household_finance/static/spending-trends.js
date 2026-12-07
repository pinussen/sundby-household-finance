"use strict";
(() => {
  const report = document.getElementById("spending-trends");
  const output = document.getElementById("trends-output");
  let version = 0;
  function reset() { version++; output.replaceChildren(); }
  async function load() {
    reset();
    if (!report.open) return;
    const token = version;
    const params = new URLSearchParams({month: $("spending-month").value, periods: $("trends-period").value});
    if ($("spending-account").value) params.set("account_id", $("spending-account").value);
    try {
      const data = await api("/api/spending-trends?" + params);
      if (token !== version) return;
      const list = document.createElement("ul");
      for (const m of data.months) {
        const item = document.createElement("li");
        item.textContent = m.month + " · " + (m.net_spending_minor !== null ? money(m.net_spending_minor) +
          " · " + m.unknown_count + " oklassificerade" : "Inga importerade SEK-poster");
        item.append(" · verifierad hel månad för " + m.covered_accounts + "/" + m.account_count + " registrerade SEK-konton");
        if (m.categories.length) {
          const breakdown = document.createElement("details"), summary = document.createElement("summary");
          summary.textContent = "Per kategori"; breakdown.append(summary);
          for (const c of m.categories) {
            const p = document.createElement("p"); p.textContent = c.category + " · " + money(c.amount_minor); breakdown.append(p);
          }
          item.append(breakdown);
        }
        if (BigInt(m.unclassified_inflow_minor) > 0n) item.append(" · oklassificerade inbetalningar " + money(m.unclassified_inflow_minor));
        list.append(item);
      }
      output.append(list);
      const average = document.createElement("p");
      average.textContent = data.average_minor === null ? "Snitt saknas för perioden på grund av täckning eller klassificering." :
        "Genomsnittlig nettoutgift per månad: " + money(data.average_minor);
      output.append(average);
      const label = document.createElement("p");
      label.textContent = data.monthly_candidates.length ? "Möjliga månadsbetalningar" : "Inga tydliga månadsserier.";
      output.append(label);
      for (const c of data.monthly_candidates) {
        const line = document.createElement("p");
        line.textContent = c.merchant + " · " + c.account + " · " + c.months + " månader · " +
          money(c.first_minor) + " → " + money(c.latest_minor);
        output.append(line);
      }
    } catch (e) { if (token === version) output.textContent = e.message; }
  }
  report.addEventListener("toggle", load);
  for (const id of ["trends-period", "spending-account", "spending-month"]) $(id).addEventListener("change", load);
  $("spending-reload").addEventListener("click", load);
  document.addEventListener("finance:spending-updated", load);
  document.addEventListener("finance:signed-out", () => { report.open = false; reset(); });
})();
