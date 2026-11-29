import { addEventListener, callable, definePlugin, removeEventListener } from "@decky/api";
import { ButtonItem, PanelSection, PanelSectionRow } from "@decky/ui";
import { useEffect, useState } from "react";
import { rows, type Snapshot } from "./status";

const read = callable<[], Snapshot>("get_snapshot");
const refresh = callable<[], Snapshot>("refresh_status");
const frontendVersion = "__MATE_PACKAGED_VERSION__";

function Content() {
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
  return <PanelSection>
    {rows(snapshot).concat([["Frontend version", frontendVersion]]).map(([key, value]) =>
      <PanelSectionRow key={key}><div>{key}</div><div style={{overflowWrap: "anywhere"}}>{value}</div></PanelSectionRow>)}
    <PanelSectionRow><ButtonItem layout="below" onClick={() =>
      refresh().catch(() => set({state: "bus_error"}))}>Refresh</ButtonItem></PanelSectionRow>
  </PanelSection>;
}

export default definePlugin(() => ({
  name: "CEC Injector Mate", titleView: <>CEC Injector Mate</>, content: <Content />,
  icon: <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true">
    <rect x="2" y="4" width="20" height="14" rx="2"/><path d="M8 21h8m-4-3v3"/>
  </svg>
}));
