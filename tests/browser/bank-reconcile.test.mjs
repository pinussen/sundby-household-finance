import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import { JSDOM } from '../../extensions/edge/node_modules/jsdom/lib/api.js';

const [html,source]=await Promise.all([
 readFile(new URL('../../src/household_finance/static/index.html',import.meta.url),'utf8'),
 readFile(new URL('../../src/household_finance/static/bank-reconcile.js',import.meta.url),'utf8'),
]);
const tick=()=>new Promise(resolve=>setImmediate(resolve));

test('bank reconciliation requires explicit choices and sends only choice indexes',async t=>{
 const dom=new JSDOM(html,{url:'https://finance.example.invalid/',runScripts:'outside-only'});
 const {window}=dom,{document}=window;
 t.after(()=>window.close());
 const $=id=>document.getElementById(id);
 const option=document.createElement('option');option.value='plan';$('account').append(option);
 const calls=[];
 const tx={counterparty:'<img src=x>',amount_minor:'12345',booked_date:'2030-01-02',reference:'12345'};
 const target={record_type:'payment',source:'seb',counterparty:'Invented shop',amount_minor:'12345',bank_payment_date:'2030-01-02'};
 window.money=v=>String(v)+' kr';
 window.refresh=async()=>{};
 window.api=async(path,options)=>{
   calls.push([path,JSON.parse(options.body)]);
   if(path.endsWith('/preview'))return {bank:'seb',from:'2030-01-01',to:'2030-01-03',preview_id:'preview',
     counts:{matched_payment:1,matched_invoice:0,needs_review:1,unmatched:0,already_imported:0,ignored_incoming:0},
     rows:[
      {index:0,transaction:tx,status:'matched_payment',reason:'reference',candidates:[],choices:[{index:0,matches:[target],evidence:'reference'}]},
      {index:1,transaction:tx,status:'needs_review',reason:'same_payment_draft',linked:[target],candidates:[target],choices:[{index:0,matches:[target],evidence:'same_payment_draft'}]}]};
   return {imported:1};
 };
 window.eval(source);
 document.dispatchEvent(new window.Event('finance:signed-in'));
 $('reconcile-preview').click();await tick();
 assert.equal($('reconcile-review').hidden,false);
 assert.equal($('reconcile-commit').disabled,true);
 assert.equal($('reconcile-rows').querySelector('img'),null);
 $('reconcile-select-suggested').click();
 assert.equal($('reconcile-commit').disabled,false);
 const confirm=$('reconcile-rows').querySelectorAll('select')[1];
 assert.equal(confirm.value,'');
 assert.match(confirm.options[1].textContent,/Samma betalning/);
 confirm.value="0";confirm.dispatchEvent(new window.Event("change"));
 $('reconcile-commit').click();await tick();
 assert.deepEqual(calls[1],[ '/api/bank-reconcile/commit',{account_id:'plan',preview_id:'preview',selections:[{row:0,choice:0},{row:1,choice:0}]}]);
 assert.match($('reconcile-status').textContent,/1 kopplingar sparade/);
 $('reconcile-preview').click();await tick();
 document.dispatchEvent(new window.Event('finance:signed-out'));
 assert.equal($('reconcile-review').hidden,true);
 assert.equal($('reconcile-rows').children.length,0);
});
