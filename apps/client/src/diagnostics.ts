export type ClientDiagnostic = {
  event: "client.error" | "http.failed" | "chat.submitted" | "chat.stream_open" |
    "chat.first_event" | "chat.stream_closed" | "chat.disconnected" | "chat.recovered" | "native.failed";
  module?: "web" | "desktop";
  level?: "INFO" | "WARNING" | "ERROR";
  trace_id?: string;
  path?: string;
  code?: string;
  stage?: string;
  status?: number;
  duration_ms?: number;
  frames?: string[];
};
let send: ((entry: ClientDiagnostic) => Promise<unknown>) | undefined;
let draining = false;
const queue: ClientDiagnostic[] = [];
export const traceId = () => crypto.randomUUID();
export function configureDiagnostics(sender: (entry: ClientDiagnostic) => Promise<unknown>) {
  send = sender; void drain();
}
export function errorFrames(error: unknown) {
  if (!(error instanceof Error)) return [];
  return (error.stack || "").split("\n").slice(1).filter((s) => /^\s*at\s|@(?:https?|tauri):/.test(s))
    .slice(0, 15).map((s) => s.replace(/\?[^\s):]+/g, "").slice(0, 350));
}
export function report(entry: ClientDiagnostic) {
  const native = globalThis.window?.__TAURI__?.core;
  const safe: ClientDiagnostic = { ...entry, module: native ? "desktop" : "web", level: entry.level || "INFO" };
  if (safe.path) safe.path = safe.path.split("?")[0].slice(0, 250);
  if (native) void native.invoke("diagnostic_event", { data: safe }).catch(() => {});
  if (queue.length < 50) queue.push(safe);
  void drain();
}
async function drain() {
  if (draining || !send) return;
  draining = true;
  try {
    while (queue.length && send) {
      const next = queue.shift()!;
      try { await send(next); } catch { /* Never recursively report a failed log upload. */ }
    }
  } finally { draining = false; }
}
