"use strict";
(() => {
  const list = document.getElementById("panel-tabs");
  if (!list) return;
  const tabs = [...list.querySelectorAll('[role="tab"][data-tab]')];
  const panels = new Map(tabs.map(tab => [tab.dataset.tab,
    document.getElementById(tab.getAttribute("aria-controls"))]));
  let current = null;

  function show(name, { focus = false } = {}) {
    if (!panels.has(name)) return false;
    for (const tab of tabs) {
      const selected = tab.dataset.tab === name;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      panels.get(tab.dataset.tab).hidden = !selected;
      if (selected && focus) tab.focus();
    }
    if (current !== name) {
      current = name;
      document.dispatchEvent(new CustomEvent("finance:tab-changed", { detail: { name } }));
    }
    return true;
  }

  for (const tab of tabs) {
    tab.addEventListener("click", () => show(tab.dataset.tab));
    tab.addEventListener("keydown", event => {
      if (event.altKey || event.ctrlKey || event.metaKey) return;
      const index = tabs.indexOf(tab);
      let next;
      if (event.key === "ArrowRight") next = (index + 1) % tabs.length;
      else if (event.key === "ArrowLeft") next = (index + tabs.length - 1) % tabs.length;
      else if (event.key === "Home") next = 0;
      else if (event.key === "End") next = tabs.length - 1;
      else return;
      event.preventDefault();
      show(tabs[next].dataset.tab, { focus: true });
    });
  }
  window.financeTabs = Object.freeze({ show });
  document.addEventListener("finance:show-tab", event => {
    show(event.detail?.name, { focus: event.detail?.focus === true });
  });
  document.addEventListener("finance:signed-out", () => show("overview"));
  show("overview");
})();
