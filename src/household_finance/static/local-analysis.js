"use strict";
(() => {
  const month = $("analysis-month"), result = $("analysis-result"), button = $("analysis-run");
  const status = {available:"Lokal modell har prioriterat de markerade observationerna.",
    disabled:"Lokalt modellstöd är avstängt.", busy:"Modellen arbetar med en annan analys.",
    unavailable:"Modellen gav inget användbart svar. Beräknade observationer visas."};
  let generation = 0;
  function clear() { generation++; result.replaceChildren(); button.disabled = false; }
  month.addEventListener("change", clear);
  button.onclick = async () => {
    clear();
    const token = generation;
    button.disabled = true;
    try {
      const data = await api("/api/local-analysis?month=" + encodeURIComponent(month.value), {method:"POST"});
      if (generation !== token) return;
      const message = document.createElement("p"); message.textContent = status[data.model_status]; result.append(message);
      const byId = new Map(data.facts.map(f => [f.id,f]));
      for (const id of new Set([...data.priority, ...byId.keys()])) {
        const f = byId.get(id), row = document.createElement("p");
        const labels = {observed_spending:() => "Bokförd nettoutgift: " + money(f.amount_minor) + ". Underlag: " + f.count + " SEK-poster.",
          missing_bookings:() => "Månaden saknar importerade SEK-poster.",
          unclassified:() => f.count + " poster har okänd typ. Granska dem i Utgifter.",
          observed_change:() => "Förändring i bokförd nettoutgift mot föregående månad: " + money(f.amount_minor) + ". Kontrollera att perioderna har jämförbar täckning."};
        row.textContent = (data.priority.includes(id) ? "Prioriterad · " : "") + labels[id](); result.append(row);
      }
    } catch (error) { if (token === generation) result.textContent = error.message; }
    finally { if (token === generation) button.disabled = false; }
  };
  document.addEventListener("finance:signed-in", () => { month.value = today.slice(0,7); });
  document.addEventListener("finance:signed-out", () => { clear(); month.value = ""; $("local-analysis").open = false; });
})();
