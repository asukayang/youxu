import { report, traceId as newTrace } from "./diagnostics";
type Invoke = <T>(cmd: string, args: Record<string, unknown>) => Promise<T>;
type Channel<T> = { onmessage: (data: T) => void };
declare global {
  interface Window {
    __TAURI__?: { core: { invoke: Invoke; Channel?: new <T>() => Channel<T> } };
  }
}
let csrf = "";
export function setCsrf(s: string) {
  csrf = s;
}
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public requestId?: string,
    public code?: string,
    public traceId?: string,
  ) {
    super(message);
  }
}
export function shell() {
  return globalThis.window?.__TAURI__?.core;
}
export const apiUrl = (path: string) =>
  (import.meta.env.VITE_API_BASE || "/api").replace(/\/$/, "") + path;
export function csrfHeaders(method: string, body?: unknown) {
  return {
    ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
    ...(method !== "GET" && csrf ? { "X-CSRF-Token": csrf } : {}),
  };
}
export function checkResponse(status: number, data: unknown, path: string, traceId?: string) {
  if (status >= 200 && status < 300) return;
  if (status === 401 && path !== "/session" && path !== "/diagnostics/client")
    globalThis.window?.dispatchEvent(new Event("youxu:expired"));
  const e = data as { message?: string; detail?: unknown; request_id?: string; trace_id?: string; code?: string } | null;
  if (!path.startsWith("/diagnostics/")) report({ event: "http.failed", level: status >= 500 ? "ERROR" : "WARNING",
    trace_id: e?.trace_id || traceId, path, status, code: e?.code || "http_status" });
  throw new ApiError(status, e?.message ||
    (typeof e?.detail === "string" ? e.detail : `请求未完成（${status}）`), e?.request_id, e?.code, e?.trace_id || traceId);
}
export async function api<T>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  let status: number, data: unknown;
  const traceId = newTrace();
  const native = shell();
  try {
    if (native) {
      const res = await native.invoke<{ status: number; body: unknown }>(
        "api_request",
        { method, path: "/api" + path, body: body ?? null, traceId },
      );
      status = res.status;
      data = res.body;
    } else {
      const res = await fetch(
        (import.meta.env.VITE_API_BASE || "/api").replace(/\/$/, "") + path,
        {
          method,
          credentials: "include",
          headers: {
            "X-Trace-ID": traceId,
            ...(body !== undefined
              ? { "Content-Type": "application/json" }
              : {}),
            ...(method !== "GET" && csrf ? { "X-CSRF-Token": csrf } : {}),
          },
          body: body === undefined ? undefined : JSON.stringify(body),
        },
      );
      status = res.status;
      const raw = await res.text();
      data = raw ? JSON.parse(raw) : null;
    }
  } catch {
    if (!path.startsWith("/diagnostics/")) report({ event: "http.failed", level: "ERROR", trace_id: traceId, path, code: "network_or_response" });
    throw new ApiError(0, "无法连接服务，请检查网络后重试。", undefined, "network_or_response", traceId);
  }
  checkResponse(status, data, path, traceId);
  return data as T;
}
export const errorText = (e: unknown) =>
  e instanceof Error ? e.message + (e instanceof ApiError && (e.traceId || e.requestId) ? `（错误编号：${e.traceId || e.requestId}）` : "") : "操作未完成，请重试。";
