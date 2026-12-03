import { afterEach, expect, test, vi } from "vitest";
afterEach(() => vi.unstubAllGlobals());

test("上报限定元数据、删除 URL 查询串，并保留代码堆栈位置", async () => {
  vi.resetModules();
  const { configureDiagnostics, report, errorFrames } = await import("../src/diagnostics");
  const sink = vi.fn(async () => {});
  configureDiagnostics(sink);
  const error = new Error("private business text");
  error.stack = "Error: private business text\n    at send (http://localhost/app.js?token=private:12:3)";
  report({ event:"client.error", trace_id:"turn-a", code:"vue_error", path:"/api/tasks?password=private", frames:errorFrames(error) });
  await vi.waitFor(() => expect(sink).toHaveBeenCalledOnce());
  const serialized = JSON.stringify(sink.mock.calls);
  expect(serialized).not.toContain("private business text");
  expect(serialized).not.toContain("password=");
  expect(serialized).not.toContain("token=");
  expect(serialized).toContain("app.js");
});

test("日志上报失败不递归上报、不影响下一项业务", async () => {
  vi.resetModules();
  const { configureDiagnostics, report } = await import("../src/diagnostics");
  const sink = vi.fn(async () => { throw new Error("offline"); });
  configureDiagnostics(sink);
  report({ event:"chat.disconnected", trace_id:"turn-a" });
  await vi.waitFor(() => expect(sink).toHaveBeenCalledOnce());
  await new Promise((r) => setTimeout(r, 5));
  expect(sink).toHaveBeenCalledTimes(1);
});

test("后端不可用时桌面仍先写入本机日志", async () => {
  vi.resetModules();
  const invoke = vi.fn(async () => {});
  vi.stubGlobal("window", { __TAURI__: { core: { invoke } } });
  const { report } = await import("../src/diagnostics");
  report({ event:"http.failed", code:"network_or_response", trace_id:"turn-local" });
  expect(invoke).toHaveBeenCalledWith("diagnostic_event", { data: expect.objectContaining({ event:"http.failed", module:"desktop", trace_id:"turn-local" }) });
});
