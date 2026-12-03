import { ApiError, shell, csrfHeaders, apiUrl, checkResponse } from "./api";
import type { ChatEvent } from "./types";
import { report, traceId as newTrace } from "./diagnostics";

// Both browser byte streams and Tauri byte channels use this exact SSE decoder.
export function eventDecoder(receive: (event: ChatEvent) => void) {
  const decoder = new TextDecoder();
  let pending = "", lines: string[] = [];
  function line(value: string) {
    if (value === "") {
      const data = lines.filter((s) => s.startsWith("data:"))
        .map((s) => s.slice(5).replace(/^ /, "")).join("\n");
      lines = [];
      if (data) {
        const event = JSON.parse(data) as ChatEvent;
        if (!event.type || !event.request_id || !Number.isInteger(event.sequence))
          throw new Error("收到无法识别的对话事件");
        receive(event);
      }
    } else if (!value.startsWith(":")) lines.push(value);
  }
  function consume(text: string) {
    pending += text;
    if (pending.length > 1000000) throw new Error("对话事件长度超出限制");
    let end: number;
    while ((end = pending.indexOf("\n")) >= 0) {
      line(pending.slice(0, end).replace(/\r$/, ""));
      pending = pending.slice(end + 1);
    }
  }
  return {
    push(bytes: Uint8Array) { consume(decoder.decode(bytes, { stream: true })); },
    finish() {
      consume(decoder.decode());
      if (pending.trim() || lines.length) throw new Error("对话连接提前中断，可恢复本轮结果");
    },
  };
}

export async function chatStream(
  path: string, body: unknown | undefined,
  receive: (event: ChatEvent) => void, signal: AbortSignal,
) {
  let done = false;
  const trace = (body as { request_id?: string } | undefined)?.request_id
    || path.match(/\/runs\/([^/]+)\/events/)?.[1] || newTrace();
  const started = performance.now();
  let first = true;
  const parser = eventDecoder((event) => {
    if (signal.aborted) return;
    if (first) {
      report({ event: "chat.first_event", trace_id: trace, duration_ms: Math.round(performance.now()-started) });
      first = false;
    }
    if (event.type === "done") done = true;
    receive(event);
  });
  const native = shell();
  report({ event: "chat.stream_open", trace_id: trace, path });
  if (native) {
    if (!native.Channel) throw new Error("桌面程序版本过旧，请安装支持流式对话的新版本");
    const channel = new native.Channel<number[]>();
    let closeChannel!: () => void;
    const closed = new Promise<void>((resolve) => { closeChannel = resolve; });
    let streamError: unknown;
    channel.onmessage = (bytes) => {
      if (!bytes.length) { closeChannel(); return; }
      if (signal.aborted || streamError) return;
      try { parser.push(new Uint8Array(bytes)); } catch (e) { streamError = e; }
    };
    const result = await native.invoke<{ status: number; body: unknown }>("api_stream", {
      path: "/api" + path, method: body === undefined ? "GET" : "POST",
      body: body ?? null, onChunk: channel, traceId: trace,
    });
    if (signal.aborted) throw new DOMException("已离开对话页面", "AbortError");
    checkResponse(result.status, result.body, path, trace);
    // Channel delivery can complete after the invoke promise (large payloads use IPC fetch).
    let timer: ReturnType<typeof setTimeout> | undefined;
    try {
      await Promise.race([closed, new Promise<never>((_, reject) => {
        timer = setTimeout(() => reject(new Error("桌面流式通道未完整结束，可恢复本轮结果")), 10000);
      })]);
    } finally { clearTimeout(timer); }
    if (streamError) throw streamError;
  } else {
    const response = await fetch(apiUrl(path), {
      method: body === undefined ? "GET" : "POST", credentials: "include", signal,
      headers: { ...csrfHeaders(body === undefined ? "GET" : "POST", body), Accept: "text/event-stream", "X-Trace-ID": trace },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!response.ok) {
      const data = await response.json().catch(() => null);
      checkResponse(response.status, data, path, trace);
    }
    if (!response.headers.get("content-type")?.includes("text/event-stream") || !response.body)
      throw new ApiError(502, "服务未返回流式对话，请确认后端已更新");
    const reader = response.body.getReader();
    try {
      while (true) {
        const { done: ended, value } = await reader.read();
        if (ended) break;
        parser.push(value);
      }
    } finally { reader.releaseLock(); }
  }
  parser.finish();
  if (!done) throw new ApiError(0, "对话连接已中断，正在核对处理结果");
  report({ event: "chat.stream_closed", trace_id: trace, duration_ms: Math.round(performance.now()-started) });
}
