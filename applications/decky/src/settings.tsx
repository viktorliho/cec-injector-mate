import { callable } from "@decky/api";
import { ButtonItem, PanelSection, PanelSectionRow, ToggleField } from "@decky/ui";
import { useEffect, useState } from "react";

const groups = [
  ["TV power", [["power_on_boot", "Turn on TV at boot"], ["power_on_resume", "Turn on TV after resume"],
                ["standby_on_suspend", "Put TV in standby on sleep"], ["standby_on_shutdown", "Put TV in standby on shutdown"]]],
  ["Host power", [["suspend_on_tv_standby", "Sleep when the TV enters standby"],
                  ["wake_host_on_tv_source_request", "Allow wake on TV source request"]]],
  ["Remote control", [["remote_input_enabled", "Use the TV remote for input"]]]
] as const;
type Key = (typeof groups)[number][1][number][0];
type Values = Record<Key, boolean> & {remote_profile: string};
type Config = Values & {revision: string};
type Reply = {result: string; configuration?: Config | null};
const read = callable<[string], Reply>("read_settings");
const apply = callable<[string, string, Values], Reply>("apply_settings");
const keys = groups.flatMap(([, fields]) => fields.map(([key]) => key));
const labels = Object.fromEntries(groups.flatMap(([, fields]) => fields.map(([k,v]) => [k,v])));

export function resultText(result: string) {
  const text: Record<string,string> = {
    success: "Completed.", permission_denied: "Permission denied. Check the enrolled desktop account and local session.",
    unavailable: "Mate is unavailable or has changed. Refresh and try again.",
    incompatible: "This configuration is incompatible.", invalid: "Unsupported setting or action.",
    unknown: "Outcome unknown. Check the current state before deciding whether to try again.",
    rejected: "Mate rejected the request.", busy: "Another action is pending.",
    conflict: "Settings changed elsewhere. Review your changes before reapplying.",
    pending: "Waiting for Mate to complete the action…", disconnected: "Injector disconnected."
  };
  return text[result] ?? "Mate could not complete the request.";
}

export function Settings({context, wake}: {context:string; wake:string}) {
  const [base, setBase] = useState<Config>();
  const [draft, setDraft] = useState<Config>();
  const [latest, setLatest] = useState<Config>();
  const [busy, setBusy] = useState(true);
  const [message, setMessage] = useState("");
  useEffect(() => {
    let live = true;
    read(context).then(r => {
      if (live) {setBase(r.configuration ?? undefined); setDraft(r.configuration ?? undefined);
        setMessage(r.result === "success" ? "" : resultText(r.result));}
    }).catch(() => {if (live) setMessage(resultText("unavailable"));})
      .finally(() => {if (live) setBusy(false);});
    return () => { live = false; };
  }, [context]);
  const dirty = keys.filter(k => base && draft && draft[k] !== base[k]);
  async function save() {
    if (!base || !draft || busy || !dirty.length) return;
    const source = latest ?? base;
    const {revision, ...values} = source;
    for (const key of dirty) values[key] = draft[key];
    setBusy(true);
    try {
      const r = await apply(context, revision, values);
      setMessage(r.result === "success" && r.configuration ? "Settings saved." : resultText(r.result));
      if (r.result === "conflict" && r.configuration) setLatest(r.configuration);
      else if (r.result === "success" && r.configuration) {
        setBase(r.configuration); setDraft(r.configuration); setLatest(undefined);
      } else if (["conflict","success","unknown","unavailable"].includes(r.result)) {
        setBase(undefined); setDraft(undefined); setLatest(undefined);
        setMessage("Reopen Settings to read the current values. " + resultText(r.result));
      }
    } catch { setBase(undefined); setDraft(undefined); setMessage(resultText("unknown")); }
    finally { setBusy(false); }
  }
  return <>
    {base && draft && groups.map(([title, fields]) => <PanelSection title={title} key={title}>
      {fields.map(([key,label]) => <PanelSectionRow key={key}><ToggleField label={label}
        description={key === "wake_host_on_tv_source_request" ?
          "Policy only. USB Wake: " + wake + ". Wake also requires host USB authorization." : undefined}
        disabled={busy || !!latest} checked={draft[key]} onChange={v => setDraft({...draft,[key]:v})}/></PanelSectionRow>)}
      {title === "Remote control" && <PanelSectionRow>Remote profile: {draft.remote_profile} (only supported profile)</PanelSectionRow>}
    </PanelSection>)}
    <PanelSection title="Settings">
      <PanelSectionRow>{message || (busy ? "Reading settings…" : dirty.length ? "Unsaved changes" : "Settings are current.")}</PanelSectionRow>
      {latest && draft && dirty.map(k => <PanelSectionRow key={k}>{labels[k]}: current {latest[k] ? "on" : "off"}, yours {draft[k] ? "on" : "off"}</PanelSectionRow>)}
      {base && <PanelSectionRow><ButtonItem disabled={busy || !dirty.length} onClick={save}>{latest ? "Confirm and reapply my changes" : "Apply changes"}</ButtonItem></PanelSectionRow>}
      {base && <PanelSectionRow><ButtonItem disabled={busy || !dirty.length} onClick={() => {
        setDraft(latest ?? base); setBase(latest ?? base); setLatest(undefined); setMessage("");
      }}>Discard edits</ButtonItem></PanelSectionRow>}
    </PanelSection>
  </>;
}
