import { test, expect, vi, afterEach } from "vitest";
import { api, setCsrf, ApiError } from "../src/api";
afterEach(() => vi.unstubAllGlobals());
test("web 写入携带当前会话 CSRF 并走相对 API", async () => {
  const send = vi.fn(async () => Response.json({ id: "task-a" }));
  vi.stubGlobal("fetch", send);
  setCsrf("session-proof");
  expect(await api("/tasks", "POST", { title: "报价" })).toEqual({
    id: "task-a",
  });
  expect(send).toHaveBeenCalledWith(
    "/api/tasks",
    expect.objectContaining({
      credentials: "include",
      headers: expect.objectContaining({ "X-CSRF-Token": "session-proof" }),
    }),
  );
});
test("桌面只把受限路径与 JSON 交给壳，不直接请求网络", async () => {
  const invoke = vi.fn(async () => ({ status: 200, body: { items: [] } }));
  vi.stubGlobal("window", { __TAURI__: { core: { invoke } } });
  expect(await api("/tasks")).toEqual({ items: [] });
  expect(invoke).toHaveBeenCalledWith("api_request", {
    method: "GET",
    path: "/api/tasks",
    body: null,
    traceId: expect.any(String),
  });
});
test("冲突响应不是成功回执", async () => {
  vi.stubGlobal("fetch", async () =>
    Response.json({ message: "版本已变更" }, { status: 409 }),
  );
  await expect(api("/tasks/a", "PATCH", {})).rejects.toBeInstanceOf(ApiError);
});
