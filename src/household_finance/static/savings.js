"use strict";
(() => {
  const root = $("savings"), form = $("savings-form"), list = $("savings-list"), note = $("savings-note");
  const states = {new:"Nytt",review:"Under utredning",planned:"Planerat",implemented:"Genomfört",rejected:"Avvisat",paused:"Pausat"};
  let generation = 0, key;
  function amount(input) {
    const raw = input.value.trim().replace(",", ".");
    if (!/^\d{1,13}(\.\d{1,2})?$/.test(raw)) throw Error("Ange kronor med högst två decimaler.");
    const [whole, fraction = ""] = raw.split(".");
    return Number(BigInt(whole) * 100n + BigInt(fraction.padEnd(2, "0")));
  }
  async function load() {
    const token = ++generation;
    list.replaceChildren();
    if (!root.open) return;
    try {
      const rows = await api("/api/savings");
      if (generation !== token) return;
      note.textContent = rows.length ? "" : "Inga sparade förslag.";
      for (const row of rows) {
        const item = document.createElement("li"), name = document.createElement("strong");
        name.textContent = row.title;
        const detail = document.createElement("p");
        detail.textContent = row.source + " · " + money(row.current_minor) + " → " + money(row.offered_minor) +
          "/mån · engångskostnad " + money(row.fee_minor) + " efter " + row.delay_months +
          " mån · möjlig besparing " + money(row.monthly_minor) + "/mån · netto första året " + money(row.first_year_minor);
        const select = document.createElement("select");
        select.setAttribute("aria-label", "Status för " + row.title);
        for (const [v, label] of Object.entries(states)) select.add(new Option(label, v));
        select.value = row.status;
        const reason = document.createElement("input");
        reason.setAttribute("aria-label", "Motivering för " + row.title);
        reason.placeholder = "Motivering"; reason.maxLength = 300; reason.value = row.reason;
        const save = document.createElement("button"); save.type = "button"; save.textContent = "Spara beslut";
        save.onclick = async () => {
          if (select.value === "rejected" && !reason.value.trim()) { note.textContent = "Ange varför förslaget avvisas."; return; }
          save.disabled = true;
          try {
            await api("/api/savings/" + row.id + "/decision", {method:"POST",body:JSON.stringify({
              revision:row.revision,status:select.value,reason:reason.value})});
            if (token === generation) await load();
          } catch (e) { if (token === generation) note.textContent = e.message; }
          finally { save.disabled = false; }
        };
        item.append(name, detail, select, reason, save); list.append(item);
      }
    } catch (e) { if (generation === token) note.textContent = e.message; }
  }
  form.addEventListener("input", () => { key = null; });
  form.onsubmit = async e => {
    e.preventDefault();
    const token = generation, button = form.querySelector("button");
    button.disabled = true;
    try {
      key ||= crypto.randomUUID();
      await api("/api/savings/" + key, {method:"PUT",body:JSON.stringify({title:form.elements.titleText.value,
        source:form.elements.source.value,current_minor:amount(form.elements.current),offered_minor:amount(form.elements.offered),
        fee_minor:amount(form.elements.fee),delay_months:Number(form.elements.delay.value)})});
      if (token === generation) { form.reset(); key = null; await load(); }
    } catch (error) { if (token === generation) note.textContent = error.message; }
    finally { button.disabled = false; }
  };
  root.addEventListener("toggle", load);
  document.addEventListener("finance:signed-out", () => {
    generation++; key = null; list.replaceChildren(); form.reset(); note.textContent = ""; root.open = false;
  });
})();
