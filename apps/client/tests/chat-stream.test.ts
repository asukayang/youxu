import { afterEach, expect, test, vi } from "vitest";
import { eventDecoder, chatStream } from "../src/chatStream";
import { setCsrf } from "../src/api";
import type { ChatEvent } from "../src/types";

afterEach(() => vi.unstubAllGlobals());
const event = (sequence: number, type: ChatEvent["type"], data = {}): ChatEvent =>
  ({ sequence, type, data, request_id: "turn-a", attempt: 1 });
const wire = (e: ChatEvent) => `id: ${e.sequence}\r\nevent: ${e.type}\r\ndata: ${JSON.stringify(e)}\r\n\r\n`;
const bytes = (text: string) => new TextEncoder().encode(text);

test("SSE 逐字节切分中文、CRLF、心跳和连续事件，仍保持内容和顺序", () => {
  const received: ChatEvent[] = [];
  const parser = eventDecoder((e) => received.push(e));
  const text = ": heartbeat\r\n\r\n" + wire(event(1, "reasoning_delta", { text: "正在核对剪辑期限🌙" }))
    + wire(event(2, "done", { status: "succeeded" }));
  for (const b of bytes(text)) parser.push(new Uint8Array([b]));
  parser.finish();
  expect(received.map((v) => v.sequence)).toEqual([1, 2]);
  expect(received[0].data.text).toBe("正在核对剪辑期限🌙");
});

test("不完整 SSE 帧不能被误判为成功", () => {
  const parser = eventDecoder(vi.fn());
  parser.push(bytes('data: {"type":"result"'));
  expect(() => parser.finish()).toThrow("中断");
});

test("网页 POST 流携带 CSRF，结果先于 done，中文可跨网络块", async () => {
  const received: ChatEvent[] = [];
  const streamBytes = bytes(wire(event(1, "reasoning_delta", { text: "考虑时间" }))
    + wire(event(2, "result", { text: "已更新" })) + wire(event(3, "done", { status: "succeeded" })));
  const send = vi.fn(async () => new Response(new ReadableStream({
    start(c) { for (let i = 0; i < streamBytes.length; i += 7) c.enqueue(streamBytes.slice(i, i + 7)); c.close(); },
  }), { headers: { "Content-Type": "text/event-stream" } }));
  vi.stubGlobal("fetch", send); setCsrf("proof");
  await chatStream("/chat/messages/stream", { text: "延期" }, (e) => received.push(e), new AbortController().signal);
  expect(send).toHaveBeenCalledWith("/api/chat/messages/stream", expect.objectContaining({
    method: "POST", credentials: "include", headers: expect.objectContaining({ "X-CSRF-Token": "proof" }),
  }));
  expect(received.map((e) => e.type)).toEqual(["reasoning_delta", "result", "done"]);
});

test("HTTP 200 但缺少 done 的断流触发恢复，不报告完成", async () => {
  vi.stubGlobal("fetch", async () => new Response(wire(event(1, "status")), { headers: { "Content-Type": "text/event-stream" } }));
  await expect(chatStream("/chat/messages/stream", {}, vi.fn(), new AbortController().signal)).rejects.toThrow("中断");
});

test("桌面通道采用同一个 SSE 解码器，不使用 fetch 或暴露令牌", async () => {
  class Channel<T> { onmessage: (data: T) => void = () => {}; }
  const fetch = vi.fn(); vi.stubGlobal("fetch", fetch);
  const invoke = vi.fn(async (_: string, args: { onChunk: Channel<number[]> }) => {
    if (_ !== "api_stream") return { status: 200, body: null };
    for (const part of [wire(event(1, "reasoning_delta", { text: "真实思考" })), wire(event(2, "done"))])
      args.onChunk.onmessage(Array.from(bytes(part)));
    args.onChunk.onmessage([]);
    return { status: 200, body: null };
  });
  vi.stubGlobal("window", { __TAURI__: { core: { invoke, Channel } } });
  const received: ChatEvent[] = [];
  await chatStream("/chat/messages/stream", { text: "延期" }, (e) => received.push(e), new AbortController().signal);
  expect(invoke).toHaveBeenCalledWith("api_stream", expect.objectContaining({ method: "POST", path: "/api/chat/messages/stream" }));
  expect(fetch).not.toHaveBeenCalled();
  expect(received[0].data.text).toBe("真实思考");
});

test("恢复流使用 GET 和 after 序号", async () => {
  const send = vi.fn(async () => new Response(wire(event(8, "done")), { headers: { "Content-Type": "text/event-stream" } }));
  vi.stubGlobal("fetch", send);
  await chatStream("/chat/runs/turn-a/events?after=7", undefined, vi.fn(), new AbortController().signal);
  expect(send).toHaveBeenCalledWith("/api/chat/runs/turn-a/events?after=7", expect.objectContaining({ method: "GET", body: undefined }));
});

test("桌面 invoke 先返回时等待字节通道结束，不误判断流", async () => {
  class Channel<T> { onmessage: (data: T) => void = () => {}; }
  const invoke = vi.fn(async (_: string, args: { onChunk: Channel<number[]> }) => {
    if (_ !== "api_stream") return { status: 200, body: null };
    setTimeout(() => {
      args.onChunk.onmessage(Array.from(bytes(wire(event(1, "done", { status: "succeeded" })))));
      args.onChunk.onmessage([]);
    }, 1);
    return { status: 200, body: null };
  });
  vi.stubGlobal("window", { __TAURI__: { core: { invoke, Channel } } });
  const receive = vi.fn();
  await chatStream("/chat/messages/stream", {}, receive, new AbortController().signal);
  expect(receive).toHaveBeenCalledOnce();
});
