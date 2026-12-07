import test from "node:test";
import assert from "node:assert/strict";
import {createRequire} from "node:module";
const {simulatePreparedness: simulate} = createRequire(import.meta.url)("../../src/household_finance/static/preparedness.js");
const flow = (amount, fields={}) => ({amount:BigInt(amount), day:1, every:1, from:1, to:36, scope:"both", ...fields});

test("partial income loss, notice period, replacement income and a one-time fee", () => {
  const result = simulate("2030-01", 6, 10000n, 2000n, [
    flow(-5000), flow(6000,{scope:"normal",day:25}), flow(2500,{scope:"scenario",from:3,day:25}),
    flow(-1000,{scope:"scenario",to:2}), flow(-500,{scope:"scenario",from:2,every:0})]);
  assert.equal(result.normal.rows[5].end,16000n);
  assert.equal(result.scenario.firstBelow,"2030-02-01");
  assert.equal(result.scenario.firstNegative,"2030-02-01");
  assert.equal(result.scenario.rows[5].end,-12500n);
});
test("last day of leap February and annual repeats across 36 months", () => {
  const r = simulate("2032-02",36,1000n,0n,[flow(-1001,{day:31,every:12})]);
  assert.equal(r.scenario.firstNegative,"2032-02-29");
  assert.equal(r.scenario.rows[35].end,-2003n);
});
test("same-day net and starting below reserve, including an empty scenario", () => {
  const r = simulate("2030-12",3,0n,1n,[flow(-20),flow(20)]);
  assert.equal(r.normal.firstBelow,"2030-12-01");
  assert.equal(r.normal.firstNegative,null);
  for (const months of [3,6,12,24,36]) assert.equal(simulate("2030-12",months,2n,1n,[]).normal.rows.length,months);
  assert.throws(() => simulate("2030-00",12,0n,0n,[]));
  assert.throws(() => simulate("2030-01",12,0n,0n,[flow(1,{from:5,to:3})]));
});
