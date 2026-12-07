"use strict";

// All cash amounts are integer öre. Flow dates are calendar dates in the
// household's simulation; no time zone or intraday ordering is assumed.
function simulatePreparedness(start, months, opening, reserve, flows) {
  if (!/^(19|20)\d\d-(0[1-9]|1[0-2])$/.test(start) || ![3,6,12,24,36].includes(months) ||
      typeof opening !== "bigint" || typeof reserve !== "bigint" || reserve < 0n || flows.length > 100)
    throw Error("Kontrollera startmånad, buffert och period.");
  for (const f of flows) {
    if (typeof f.amount !== "bigint" || !Number.isInteger(f.day) || f.day < 1 || f.day > 31 ||
        !Number.isInteger(f.from) || !Number.isInteger(f.to) || f.from < 1 || f.to > 36 || f.from > f.to ||
        ![0,1,3,12].includes(f.every) || !["both","normal","scenario"].includes(f.scope))
      throw Error("Kontrollera flödenas belopp, dagar och månader.");
  }
  const [year, month] = start.split("-").map(Number);
  function run(scope) {
    let balance = opening, minimum = opening;
    let firstBelow = opening < reserve ? start + "-01" : null;
    let firstNegative = opening < 0n ? start + "-01" : null;
    const rows = [];
    for (let i = 1; i <= months; i++) {
      const last = new Date(Date.UTC(year, month + i - 1, 0));
      const monthKey = last.toISOString().slice(0, 7);
      const days = last.getUTCDate(), daily = Array(days).fill(0n);
      for (const f of flows) {
        if (f.scope !== "both" && f.scope !== scope) continue;
        if (i < f.from || i > f.to) continue;
        if (f.every === 0 ? i !== f.from : (i - f.from) % f.every !== 0) continue;
        daily[Math.min(days, f.day) - 1] += f.amount;
      }
      let monthLow = balance;
      for (const [index, net] of daily.entries()) {
        balance += net;
        if (balance < monthLow) monthLow = balance;
        const day = monthKey + "-" + String(index + 1).padStart(2, "0");
        if (!firstBelow && balance < reserve) firstBelow = day;
        if (!firstNegative && balance < 0n) firstNegative = day;
      }
      if (monthLow < minimum) minimum = monthLow;
      rows.push({month:monthKey, end:balance, minimum:monthLow});
    }
    return {rows, minimum, firstBelow, firstNegative};
  }
  return {normal:run("normal"), scenario:run("scenario")};
}

if (typeof module !== "undefined") module.exports = {simulatePreparedness};
if (typeof document !== "undefined") (() => {
  const form = $("preparedness-form"), flows = $("preparedness-flows"), output = $("preparedness-result");
  const levels = new Map(), level = $("preparedness-level");
  let latest = null;
  function clear() { latest = null; $("preparedness-keep").disabled = true; output.replaceChildren(); }
  function add() {
    if (flows.children.length >= 100) return;
    const node = $("preparedness-flow").content.firstElementChild.cloneNode(true);
    node.querySelector("button").onclick = () => { node.remove(); clear(); };
    flows.append(node); clear(); return node;
  }
  function minor(input) {
    const v = input.value.trim().replace(",", ".");
    if (!/^-?\d{1,13}(\.\d{1,2})?$/.test(v)) throw Error("Ange ett belopp i kronor med högst två decimaler.");
    const [whole, fraction=""] = v.replace("-", "").split(".");
    return (v.startsWith("-") ? -1n : 1n) * (BigInt(whole)*100n + BigInt(fraction.padEnd(2,"0")));
  }
  $("preparedness-add").onclick = add;
  form.addEventListener("input", clear);
  form.onsubmit = e => {
    e.preventDefault(); clear();
    try {
      const events = Array.from(flows.children, node => {
        const field = name => node.querySelector("[name=" + name + "]");
        return {amount:minor(field("amount")), scope:field("scope").value, day:Number(field("day").value),
          every:Number(field("every").value), from:Number(field("from").value), to:Number(field("to").value)};
      });
      const result = simulatePreparedness($("preparedness-start").value, Number($("preparedness-months").value),
        minor($("preparedness-opening")), minor($("preparedness-reserve")), events);
      for (const [key, label] of [["normal","Normalläge"],["scenario","Scenario"]]) {
        const r = result[key], p = document.createElement("p");
        p.textContent = label + " · lägsta saldo " + money(r.minimum) + " · under vald gräns: " +
          (r.firstBelow || "aldrig under perioden") + " · negativt saldo: " + (r.firstNegative || "aldrig under perioden");
        output.append(p);
      }
      const table = document.createElement("table"), head = table.createTHead().insertRow();
      for (const label of ["Månad","Normalt slutsaldo","Scenario, slutsaldo","Scenario, lägsta saldo"]) {
        const th = document.createElement("th"); th.textContent = label; head.append(th);
      }
      const body = table.createTBody();
      result.scenario.rows.forEach((r,i) => {
        const tr = body.insertRow();
        for (const value of [r.month, money(result.normal.rows[i].end), money(r.end), money(r.minimum)])
          tr.insertCell().textContent = value;
      });
      output.append(table);
      latest = {start:$("preparedness-start").value, months:$("preparedness-months").value,
        opening:$("preparedness-opening").value, reserve:$("preparedness-reserve").value,
        flows:Array.from(flows.children, node => Object.fromEntries(
          Array.from(node.querySelectorAll("[name]"), el => [el.name, el.value]))),
        result:result.scenario};
      $("preparedness-keep").disabled = false;
    } catch (error) { output.textContent = error.message; }
  };
  function showLevels() {
    const list = $("preparedness-levels"); list.replaceChildren();
    $("preparedness-restore").disabled = !levels.has(level.value);
    for (const [name, item] of levels) {
      const p = document.createElement("li");
      p.textContent = name + " · från " + item.start + " · " + item.months + " mån · startsaldo " +
        money(minor({value:item.opening})) + " · lägsta saldo " + money(item.result.minimum) +
        " · slutsaldo " + money(item.result.rows.at(-1).end) + " · första negativa dag: " +
        (item.result.firstNegative || "ingen under perioden");
      list.append(p);
    }
  }
  level.onchange = showLevels;
  $("preparedness-keep").onclick = () => {
    if (!latest || (levels.has(level.value) && !window.confirm("Ersätt den sparade nivån?"))) return;
    levels.set(level.value, latest); showLevels();
  };
  $("preparedness-restore").onclick = () => {
    const item = levels.get(level.value);
    if (!item) return;
    $("preparedness-start").value = item.start; $("preparedness-months").value = item.months;
    $("preparedness-opening").value = item.opening; $("preparedness-reserve").value = item.reserve;
    flows.replaceChildren();
    for (const saved of item.flows) {
      const node = add();
      for (const [name,value] of Object.entries(saved)) node.querySelector("[name=" + name + "]").value = value;
    }
    form.requestSubmit();
  };
  document.addEventListener("finance:signed-in", () => { $("preparedness-start").value = today.slice(0,7); });
  document.addEventListener("finance:signed-out", () => {
    form.reset(); levels.clear(); level.selectedIndex = 0; showLevels(); flows.replaceChildren(); clear(); add(); $("preparedness").open = false;
  });
  add();
})();
