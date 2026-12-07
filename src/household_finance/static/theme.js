"use strict";
(()=>{
 const select=document.getElementById("theme-choice");
 const key="household-finance-theme";
 let preference="system";
 try{const saved=localStorage.getItem(key);if(["system","light","dark"].includes(saved))preference=saved;}catch{}
 const media=typeof matchMedia==="function"?matchMedia("(prefers-color-scheme: dark)"):null;
 function apply(){
   document.documentElement.dataset.theme=preference==="system"?(media?.matches?"dark":"light"):preference;
   select.value=preference;
 }
 select.addEventListener("change",()=>{
   preference=select.value;
   try{localStorage.setItem(key,preference);}catch{}
   apply();
 });
 media?.addEventListener?.("change",apply);
 apply();
})();
