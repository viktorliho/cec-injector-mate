import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {rows} from "../src/status.ts";
test("unavailable states provide guidance", () => {
  for (const state of ["connecting", "stopped", "missing", "bus_error", "incompatible"])
    assert.ok(rows({state})[0][1].length > 10);
});
test("unavailable addresses and a valid zero stay distinct", () => {
  const data = Object.fromEntries(rows({state:"ready",version:{api:"1.1",product:"test"},
    status:{connected:false,session:"disconnected",device:"",physical:null,logical:0,wake:"Unknown"}}));
  assert.equal(data.Injector, "Disconnected");
  assert.equal(data["Physical address"], "Unavailable");
  assert.equal(data["Logical address"], "0");
});
test("panel has a stable native refresh control", () => {
  const source = readFileSync(new URL("../src/index.tsx", import.meta.url), "utf8");
  assert.equal(source.match(/<ButtonItem\b/g)?.length, 1);
  assert.match(source, />Refresh<\/ButtonItem>/);
});
test("compiled panel wires controller activation and releases its listener", async () => {
  const calls = [];
  let cleanup;
  globalThis.window = {__DECKY_SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED_deckyLoaderAPIInit: {
    connect: () => ({_version:2, callable:name=>async()=>{calls.push(name); return {state:"missing"};},
      addEventListener:()=>17, removeEventListener:(name,id)=>calls.push([name,id])})}};
  globalThis.SP_REACT = {useState:()=>[{state:"missing"},()=>{}], useEffect:fn=>{cleanup=fn();}};
  const element = (type, props) => ({type, props});
  globalThis.SP_JSX = {jsx:element, jsxs:element};
  globalThis.DFL = {PanelSection:"section", PanelSectionRow:"row", ButtonItem:"button"};
  const plugin = (await import("../dist/index.js")).default();
  const panel = plugin.content.type();
  const button = panel.props.children[1].props.children;
  assert.equal(button.type, "button");
  await button.props.onClick();
  cleanup();
  assert.deepEqual(calls, ["get_snapshot","refresh_status",["mate_status",17]]);
});
