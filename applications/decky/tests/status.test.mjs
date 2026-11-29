import test from "node:test";
import assert from "node:assert/strict";
import React from "react";
import * as jsxRuntime from "react/jsx-runtime";
import renderer from "react-test-renderer";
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
const keys = ["power_on_boot","power_on_resume","standby_on_suspend","standby_on_shutdown","suspend_on_tv_standby","wake_host_on_tv_source_request","remote_input_enabled"];
const cfg = {...Object.fromEntries(keys.map(k=>[k,false])),remote_profile:"steamos-parity",revision:"9007199254741099"};
const ready = {state:"ready",context:"owner",version:{api:"1.1",product:"dev",sha:"abcd"},
  status:{connected:true,available:true,session:"connected",physical:0x1000,logical:4,wake:"Not armed",count:"1",selected:"fe123456"}};
const act = renderer.act;
let instance = 0;
async function panel(initial=ready) {
  const log = [];
  const handlers = {
    get_snapshot:()=>initial, refresh_status:()=>initial,
    read_settings:()=>({result:"success",configuration:{...cfg}}),
    apply_settings:(_ctx,_rev,values)=>({result:"success",configuration:{...values,revision:"9007199254741100"}}),
    request_action:()=>({result:"success"}), export_diagnostics:()=>({result:"success"})
  };
  let listener;
  globalThis.window = {__DECKY_SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED_deckyLoaderAPIInit:{
    connect:()=>({_version:2, callable:name=>async(...args)=>{log.push([name,...args]);return handlers[name](...args);},
      addEventListener:(_name,fn)=>{listener=fn;return 17;},removeEventListener:(name,id)=>log.push([name,id])})}};
  globalThis.SP_REACT=React;
  globalThis.SP_JSX=jsxRuntime;
  globalThis.DFL={Focusable:"group",PanelSection:"section",PanelSectionRow:"row",ButtonItem:"button",ToggleField:"toggle"};
  const plugin=(await import(`../dist/index.js?test=${++instance}`)).default();
  let tree;
  await act(async()=>{tree=renderer.create(plugin.content);});
  const button=name=>tree.root.findAllByType("button").find(el=>el.props.children===name);
  return {tree, log, handlers, button, text:()=>JSON.stringify(tree.toJSON()),
    click:async name=>{const b=button(name);assert.ok(b,name);assert.ok(!b.props.disabled,name);await act(async()=>{await b.props.onClick();});},
    toggle:async label=>{const t=tree.root.findAllByType("toggle").find(el=>el.props.label===label);
      await act(async()=>t.props.onChange(!t.props.checked));},
    update:async value=>act(async()=>listener(value)),close:async()=>act(async()=>tree.unmount())};
}
test("controller navigation, refresh and unload",async()=>{
  const p=await panel();
  await p.click("Refresh");await p.click("About");
  assert.match(p.text(),/Updates have not been checked/);
  await act(async()=>p.tree.root.findByType("group").props.onCancel({stopPropagation(){}}));
  await p.click("Diagnostics");assert.match(p.text(),/fe123456/);
  await p.click("Save redacted diagnostics");assert.match(p.text(),/Saved to Documents/);
  await p.close();assert.deepEqual(p.log.at(-1),["mate_status",17]);
  assert.ok(!p.log.some(([method])=>method==="request_action"));
});
test("settings draft, discard, complete CAS and explicit conflict merge",async()=>{
  const p=await panel();await p.click("Settings");
  assert.equal(p.tree.root.findAllByType("toggle").length,7);
  await p.toggle("Turn on TV at boot");assert.match(p.text(),/Unsaved changes/);
  await p.click("Discard edits");assert.ok(p.button("Apply changes").props.disabled);
  await p.toggle("Turn on TV at boot");
  const current={...cfg,remote_input_enabled:true,revision:"9007199254741101"};
  p.handlers.apply_settings=()=>({result:"conflict",configuration:current});
  await p.click("Apply changes");
  const writes=()=>p.log.filter(([m])=>m==="apply_settings");
  assert.equal(writes().length,1);
  assert.deepEqual(writes()[0],["apply_settings","owner",cfg.revision,
    {...Object.fromEntries(keys.map(k=>[k,k==="power_on_boot"])),remote_profile:"steamos-parity"}]);
  assert.match(p.text(),/changed elsewhere/);
  p.handlers.apply_settings=()=>({result:"success",configuration:{...current,power_on_boot:true}});
  await p.click("Confirm and reapply my changes");
  assert.equal(writes()[1][2],current.revision);assert.equal(writes()[1][3].remote_input_enabled,true);
  assert.match(p.text(),/Settings saved/);await p.close();
});
test("standby confirmation, pending, failed and unknown outcomes",async()=>{
  const p=await panel();await p.click("Diagnostics");
  await p.click("Put TV in standby");await p.click("Cancel standby");
  assert.ok(!p.log.some(([m])=>m==="request_action"));
  await p.click("Put TV in standby");
  let finish;
  p.handlers.request_action=()=>new Promise(resolve=>{finish=resolve;});
  const confirm=p.button("Confirm TV standby");
  let pending;
  await act(async()=>{pending=confirm.props.onClick();});
  assert.match(p.text(),/Waiting for Mate/);assert.ok(p.button("Turn on TV").props.disabled);
  await act(async()=>{finish({result:"unknown"});await pending;});assert.match(p.text(),/Outcome unknown/);
  p.handlers.request_action=()=>({result:"permission_denied"});
  await p.click("Turn on TV");assert.match(p.text(),/Permission denied/);
  p.handlers.request_action=()=>({result:"success"});
  await p.click("Make active source");assert.match(p.text(),/Completed/);
  await p.update({...ready,status:{...ready.status,connected:false}});
  assert.ok(p.button("Turn on TV").props.disabled);await p.close();
});
test("incompatible or stopped service suppresses settings and physical actions",async()=>{
  const p=await panel({state:"incompatible",reason:"API mismatch"});await p.click("Settings");
  assert.match(p.text(),/API mismatch/);assert.equal(p.tree.root.findAllByType("toggle").length,0);
  await p.update({state:"stopped"});assert.match(p.text(),/installed but unavailable/);
  await p.click("Back to status");await p.click("Diagnostics");assert.ok(p.button("Make active source").props.disabled);
  await p.close();
});
