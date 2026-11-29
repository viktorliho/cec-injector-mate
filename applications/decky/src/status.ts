export interface Snapshot {
  state: string;
  context?: string;
  action?: {name?:string; result:string};
  sequence?: number;
  reason?: string;
  observed_product?: string;
  version?: {product: string; api: string; sha:string};
  status?: {available: boolean; connected: boolean; session: string; device: string; wake: string;
            selected?:string; count?:string; wake_configured?:boolean | null; physical: number | null; logical: number | null};
}

export function rows(snapshot: Snapshot): [string, string][] {
  const guidance: Record<string, string> = {
    connecting: "Connecting to Mate…",
    stopped: "Mate is installed but unavailable. Check its service in Desktop Mode.",
    missing: "No active Mate installation found. Run the Desktop Mode installer.",
    bus_error: "Cannot read the system bus. Check Mate in Desktop Mode, then refresh.",
    incompatible: snapshot.reason || "Incompatible Mate API. Check the installed version."
  };
  if (snapshot.state !== "ready" || !snapshot.status || !snapshot.version)
    return [["Service", guidance[snapshot.state] || "Status unavailable. Refresh to retry."],
      ...(snapshot.observed_product ? [["Mate version", snapshot.observed_product] as [string, string]] : [])];
  const s = snapshot.status;
  return [
    ["Service", (s.available ? "Available" : "Starting") + " · API " + snapshot.version.api + " compatible"],
    ["Injector", s.connected ? "Connected" : "Disconnected"],
    ["Session", s.session],
    ...(s.device ? [["Device", s.device] as [string, string]] : []),
    ["Physical address", s.physical === null ? "Unavailable" :
      s.physical.toString(16).toUpperCase().padStart(4, "0").split("").join(".")],
    ["Logical address", s.logical === null ? "Unavailable" : String(s.logical)],
    ["USB Remote Wake", s.wake], ["Mate version", snapshot.version.product]
  ];
}
