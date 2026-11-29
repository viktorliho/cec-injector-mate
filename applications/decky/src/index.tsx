import { addEventListener, callable, definePlugin, removeEventListener } from "@decky/api";
import { ButtonItem, Focusable, Navigation, PanelSection, PanelSectionRow } from "@decky/ui";
import { useEffect, useState } from "react";
import { Settings, resultText } from "./settings";
import { rows, type Snapshot } from "./status";

const read = callable<[], Snapshot>("get_snapshot");
const refresh = callable<[], Snapshot>("refresh_status");
const frontendVersion = "__MATE_PACKAGED_VERSION__";

const requestAction = callable<[string,string], {result:string}>("request_action");
const diagnosticExport = callable<[], {result:string}>("export_diagnostics");
const actions = {power_on_tv:"Turn on TV", standby_tv:"Put TV in standby", make_active_source:"Make active source"};
type Section = "Status" | "Settings" | "Diagnostics" | "About";

function Content() {
  const [section, navigate] = useState<Section>("Status");
  const [confirm, setConfirm] = useState<string>();
  const [feedback, setFeedback] = useState("");
  const [busy, setBusy] = useState(false);
  const [snapshot, set] = useState<Snapshot>({state: "connecting"});
  useEffect(() => {
    let mounted = true;
    let observed = false;
    const listener = addEventListener<[Snapshot]>("mate_status", value => {
      observed = true;
      if (mounted) set(value);
    });
    read().then(value => { if (mounted && !observed) set(value); })
      .catch(() => { if (mounted && !observed) set({state: "bus_error"}); });
    return () => { mounted = false; removeEventListener("mate_status", listener); };
  }, []);
  const ready = snapshot.state === "ready" && !!snapshot.context;
  function open(next: Section) {navigate(next); setConfirm(undefined); setFeedback("");}
  async function action(name: string) {
    if (!ready || !snapshot.context || busy || !snapshot.status?.connected) return;
    if (name === "standby_tv" && confirm !== snapshot.context) {setConfirm(snapshot.context); return;}
    setConfirm(undefined); setBusy(true); setFeedback(resultText("pending"));
    try { const reply = await requestAction(snapshot.context, name); setFeedback(resultText(reply.result)); }
    catch {setFeedback(resultText("unknown"));}
    finally {setBusy(false);}
  }
  return <Focusable onCancel={e => {if (section !== "Status") {
    e.stopPropagation(); if (confirm) setConfirm(undefined); else open("Status");
  }}}>
    <PanelSection title={section}>
      {section !== "Status" && <PanelSectionRow><ButtonItem onClick={() => open("Status")}>Back to status</ButtonItem></PanelSectionRow>}
      {section === "Status" && <>
        {rows(snapshot).slice(0,2).map(([k,v]) => <PanelSectionRow key={k}>{k}: {v}</PanelSectionRow>)}
        {(["Settings","Diagnostics","About"] as Section[]).map(s => <PanelSectionRow key={s}><ButtonItem onClick={() => open(s)}>{s}</ButtonItem></PanelSectionRow>)}
        <PanelSectionRow><ButtonItem onClick={() => refresh().catch(() => set({state:"bus_error"}))}>Refresh</ButtonItem></PanelSectionRow>
      </>}
      {section === "Settings" && !ready && <PanelSectionRow>{rows(snapshot)[0][1]}</PanelSectionRow>}
      {section === "Diagnostics" && <>
        {rows(snapshot).filter(([k]) => k !== "Device").map(([k,v]) => <PanelSectionRow key={k}>{k}: {v}</PanelSectionRow>)}
        <PanelSectionRow>Frontend: {frontendVersion}</PanelSectionRow>
        <PanelSectionRow>Mate source: {snapshot.version?.sha ?? "Unknown"}</PanelSectionRow>
        <PanelSectionRow>Selected adapter: {snapshot.status?.selected ?? "Unavailable"}</PanelSectionRow>
        <PanelSectionRow>Discovered adapters: {snapshot.status?.count ?? "Unknown"}</PanelSectionRow>
        <PanelSectionRow>Wake configured: {snapshot.status?.wake_configured == null ? "Unknown" : snapshot.status.wake_configured ? "Yes" : "No"}</PanelSectionRow>
        {Object.entries(actions).map(([name,label]) => <PanelSectionRow key={name}><ButtonItem
          disabled={!ready || !snapshot.status?.connected || busy || snapshot.action?.result === "pending"}
          onClick={() => action(name)}>{name === "standby_tv" && confirm && confirm === snapshot.context ? "Confirm TV standby" : label}</ButtonItem></PanelSectionRow>)}
        {confirm && <PanelSectionRow><ButtonItem onClick={() => setConfirm(undefined)}>Cancel standby</ButtonItem></PanelSectionRow>}
        {snapshot.action?.name && <PanelSectionRow>{actions[snapshot.action.name as keyof typeof actions]}: {resultText(snapshot.action.result)}</PanelSectionRow>}
        <PanelSectionRow><ButtonItem onClick={async () => {
          try {const r = await diagnosticExport(); setFeedback(r.result === "success" ?
            "Saved to Documents/CEC Injector Mate diagnostics.json." : r.result === "exists" ?
            "Move the previous report from Documents before exporting again." : "Could not save the report. Check your Documents folder in Desktop Mode.");}
          catch {setFeedback("Diagnostic export unavailable.");}
        }}>Save redacted diagnostics</ButtonItem></PanelSectionRow>
        {feedback && <PanelSectionRow>{feedback}</PanelSectionRow>}
      </>}
      {section === "About" && <>
        <PanelSectionRow>Frontend installed: {frontendVersion}</PanelSectionRow>
        <PanelSectionRow>Mate: {snapshot.version?.product ?? snapshot.observed_product ?? rows(snapshot)[0][1]}</PanelSectionRow>
        <PanelSectionRow>API: {ready ? snapshot.version?.api + " compatible" : "Compatibility unconfirmed"}</PanelSectionRow>
        <PanelSectionRow>Mate source: {snapshot.version?.sha ?? "Unavailable"}</PanelSectionRow>
        <PanelSectionRow>Updates have not been checked. See official releases in Desktop Mode.</PanelSectionRow>
        <PanelSectionRow><ButtonItem onClick={() => Navigation.NavigateToExternalWeb("https://github.com/viktorliho/cec-injector-mate")}>Official Mate repository</ButtonItem></PanelSectionRow>
      </>}
    </PanelSection>
    {section === "Settings" && ready && <Settings key={snapshot.context} context={snapshot.context!} wake={snapshot.status?.wake ?? "Unknown"}/>}
  </Focusable>;
}

export default definePlugin(() => ({
  name: "CEC Injector Mate", titleView: <>CEC Injector Mate</>, content: <Content />,
  icon: <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true">
    <rect x="2" y="4" width="20" height="14" rx="2"/><path d="M8 21h8m-4-3v3"/>
  </svg>
}));
