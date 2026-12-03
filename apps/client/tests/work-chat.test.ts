import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { createRenderer, nextTick, reactive } from "vue";
import Work from "../src/pages/Work.vue";
import Calendar from "../src/pages/Calendar.vue";
import type { ChatEvent } from "../src/types";

// FullCalendar needs a real DOM; the week view is checked through the options it receives.
const grid = vi.hoisted(() => ({ options: null as Record<string, any> | null }));
vi.mock("@fullcalendar/vue3", () => ({
  default: { props: ["options"], setup: (p: { options: unknown }) => { grid.options = p.options as Record<string, any>; return () => null; } },
}));
vi.mock("@fullcalendar/timegrid", () => ({ default: [] }));

// A small Vue host exercises the actual component without browser dependencies.
type Node = {
  tag: string; tagName: string; text: string; props: Record<string, any>;
  children: Node[]; parent: Node | null; value: string;
  scrollHeight: number; scrollTop: number; clientHeight: number;
  scrollTo: (...args: number[]) => void; addEventListener: () => void;
  getRootNode: () => { activeElement: null }; focus: ReturnType<typeof vi.fn>;
};
function node(tag: string, text = ""): Node {
  return { tag, tagName: tag.toUpperCase(), text, props: {}, children: [], parent: null, value: "",
    scrollHeight: 100, scrollTop: 0, clientHeight: 100, scrollTo: vi.fn(), addEventListener() {},
    getRootNode: () => ({ activeElement: null }), focus: vi.fn() };
}
const renderer = createRenderer<Node, Node>({
  createElement: (tag) => node(tag), createText: (text) => node("#text", text),
  createComment: (text) => node("#comment", text),
  setText: (n, text) => { n.text = text; },
  setElementText: (n, text) => { n.text = text; n.children = []; },
  parentNode: (n) => n.parent,
  nextSibling: (n) => n.parent?.children[n.parent.children.indexOf(n) + 1] || null,
  patchProp: (n, key, _prev, value) => { n.props[key] = value; },
  insert(n, parent, anchor) {
    if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1);
    n.parent = parent;
    const index = anchor ? parent.children.indexOf(anchor) : -1;
    if (index < 0) parent.children.push(n); else parent.children.splice(index, 0, n);
  },
  remove(n) { if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1); n.parent = null; },
});
let workspace: any;
let release: () => void;
let receive: (event: ChatEvent) => void;
let root: Node;
let app: ReturnType<typeof renderer.createApp>;
const stream = vi.hoisted(() => vi.fn());
const request = vi.hoisted(() => vi.fn());
vi.mock("../src/store", () => ({ useWorkspace: () => workspace }));
vi.mock("../src/chatStream", () => ({ chatStream: stream }));
vi.mock("../src/api", () => ({ api: request, errorText: (e: Error) => e.message }));
vi.mock("../src/components/PaneDivider.vue", () => ({ default: { render: () => null } }));
function all(n: Node, predicate: (n: Node) => boolean): Node[] {
  return [...(predicate(n) ? [n] : []), ...n.children.flatMap((c) => all(c, predicate))];
}
const text = (n: Node): string => n.text + n.children.map(text).join("");
const tick = async () => { for (let i = 0; i < 6; i++) await nextTick(); };

beforeEach(async () => {
  vi.stubGlobal("document", { activeElement: null });
  vi.stubGlobal("Document", class {});
  vi.stubGlobal("ShadowRoot", class {});
  workspace = reactive({ draft: "", slots: [], notices: [], date: new Date(), refresh: vi.fn(async () => {}), markRead: vi.fn() });
  request.mockImplementation(async (path: string) => path === "/chat/messages" ? { items: [] } : { configured: true });
  stream.mockImplementation((_path, _body, cb) => { receive = cb; return new Promise<void>((resolve) => { release = resolve; }); });
  root = node("root"); app = renderer.createApp(Work);
  app.component("RouterLink", { render: () => null });
  app.mount(root); await tick();
});
afterEach(() => { release?.(); app?.unmount(); vi.clearAllMocks(); vi.unstubAllGlobals(); });

async function submit(value: string) {
  workspace.draft = value; await tick();
  const form = all(root, (n) => n.tag === "form")[0];
  const result = form.props.onSubmit({ preventDefault() {} });
  await tick(); return { result };
}

test("请求尚未返回时消息已上屏、输入框已清空且可继续编辑草稿", async () => {
  await submit("剪辑改到下周一之前");
  expect(stream).toHaveBeenCalledTimes(1);
  expect(workspace.draft).toBe("");
  expect(all(root, (n) => n.tag === "article").some((n) => text(n).includes("剪辑改到下周一之前"))).toBe(true);
  expect(text(root)).toContain("已接收，正在准备");
  expect(all(root, (n) => n.tag === "textarea")[0].props.readonly).toBeUndefined();
  workspace.draft = "下一条草稿";
  release(); await tick();
  expect(workspace.draft).toBe("下一条草稿");
});

test("实际推理逐步显示，只有 result 事件才显示成功，重复事件不重复追加", async () => {
  await submit("剪辑延期");
  const rid = stream.mock.calls[0][1].request_id;
  const event = (sequence: number, type: ChatEvent["type"], data: any): ChatEvent => ({ request_id: rid, sequence, type, attempt: 1, data });
  receive(event(1, "accepted", { user_message_id: "u1", assistant_message_id: "a1" }));
  receive(event(2, "reasoning_delta", { text: "正在定位剪辑任务" }));
  receive(event(2, "reasoning_delta", { text: "正在定位剪辑任务" }));
  await tick();
  expect(text(root)).toContain("正在定位剪辑任务");
  expect(text(root).split("正在定位剪辑任务")).toHaveLength(2);
  expect(text(root)).not.toContain("已更新期限");
  receive(event(3, "result", { action: "update_task", text: "已更新期限" }));
  receive(event(4, "done", { status: "succeeded" }));
  release(); await tick();
  expect(text(root)).toContain("已更新期限");
  expect(all(root, (n) => n.tag === "details")[0].props.open).toBe(false);
});

test("失败消息保留，重试复用请求标识和消息位置", async () => {
  await submit("剪辑延期");
  const rid = stream.mock.calls[0][1].request_id;
  receive({ request_id: rid, sequence: 1, type: "error", attempt: 1, data: { code: "model_structure", message: "模型动作无法执行" } });
  receive({ request_id: rid, sequence: 2, type: "done", attempt: 1, data: { status: "failed" } });
  release(); await tick();
  expect(text(root)).toContain("模型动作无法执行");
  const retry = all(root, (n) => n.tag === "button" && text(n) === "重试")[0];
  retry.props.onClick(); await tick();
  expect(stream.mock.calls[1][1].request_id).toBe(rid);
  expect(all(root, (n) => n.tag === "article")).toHaveLength(2);
});

test("HTTP 校验拒绝直接展示原因，不误报连接中断或尝试恢复不存在的请求", async () => {
  stream.mockRejectedValueOnce(Object.assign(new Error("会话校验失败，请刷新"), { status: 403 }));
  await submit("剪辑延期"); await tick();
  expect(text(root)).toContain("会话校验失败，请刷新");
  expect(text(root)).toContain("重试");
  expect(request.mock.calls.some(([path]) => String(path).startsWith("/chat/runs/"))).toBe(false);
});

test("提交已成功但连接丢失时查询原回执，不把任务改动显示为失败", async () => {
  stream.mockImplementationOnce(async (_path, _body, cb) => {
    receive = cb;
    throw new Error("网络中断");
  });
  request.mockImplementation(async (path: string) => path.startsWith("/chat/runs/") ? {
    user_message_id: "saved-user", assistant_message_id: "saved-assistant", status: "succeeded",
    stage: "succeeded", sequence: 8, reasoning: "已核对", error: null,
    result: { action: "update_task", text: "期限已更新，原结果已恢复" },
  } : { configured: true });
  await submit("剪辑延期"); await tick();
  expect(text(root)).toContain("期限已更新，原结果已恢复");
  expect(text(root)).not.toContain("暂时无法核对");
  expect(stream).toHaveBeenCalledTimes(1);
});

const reminder = {
  id: "n1", task_id: "t1", kind: "progress",
  text: "测试与修改：预计完成时间到了，现在进展如何？",
  created_at: "2026-11-26T09:00:00+08:00", received_at: null, read_at: null,
};
const about = { notice_id: "n1", task_id: "t1", kind: "progress" };
const slot = (id: string, held = false) => ({
  id, task_id: "t1", title: "剪辑", kind: "reference", start: new Date().toISOString(), end: null,
  held, task_status: held ? "paused" : "doing",
});
const button = (label: string) => all(root, (n) => n.tag === "button" && text(n) === label)[0];
const cards = () => all(root, (n) => n.props.class === "notice");
const inputs = () => all(root, (n) => n.tag === "input");
const userTurns = () => all(root, (n) => n.tag === "article" && n.props.class === "message user");
const ids = () => workspace.notices.map((n: { id: string }) => n.id);
// 可见内容：跳过 v-if 留下的占位注释。
const shown = (n: Node) => n.children.filter((c) => c.tag !== "#comment").map(text);
const pressEnter = (n: Node, isComposing: boolean, preventDefault = () => {}) =>
  n.props.onKeydown({ key: "Enter", isComposing, preventDefault });

test("点击快捷回复：以按钮文字发送并带上 about，提醒从列表移走，对话里在消息上方引用提醒", async () => {
  workspace.notices = [reminder]; await tick();
  expect(all(cards()[0], (n) => n.tag === "button").map(text)).toEqual(["标记已读", "做完了", "还剩一些", "还没开始", ""]);
  button("做完了").props.onClick(); await tick();
  expect(stream.mock.calls[0][0]).toBe("/chat/messages/stream");
  expect(stream.mock.calls[0][1]).toEqual({ text: "做完了", request_id: expect.any(String), about });
  expect(ids()).toEqual([]);
  expect(cards()).toHaveLength(0);
  expect(text(root)).not.toContain("待回复提醒");
  expect(shown(userTurns()[0])).toEqual(["回复提醒：测试与修改：预计完成时间到了，现在进展如何？", "做完了"]);
  release(); await tick();
});

test("快捷回复按提醒类型给出，没有约定的类型只留输入框", async () => {
  const expected: Record<string, string[]> = {
    start: ["开始做", "稍后再说"], progress: ["做完了", "还剩一些", "还没开始"], due: ["已交付", "要延期"],
    follow_up: ["收到了", "还没到"], fixed: ["开始了", "推迟一点"], risk: ["帮我调整", "先这样"], other: [],
  };
  workspace.notices = Object.keys(expected).map((kind, i) => ({ ...reminder, id: "n" + i, kind })); await tick();
  expect(cards().map((c) => all(c, (n) => n.tag === "button").map(text).slice(1, -1))).toEqual(Object.values(expected));
  expect(inputs()).toHaveLength(7);
});

test("提醒输入框回车发送输入的文字且不动主输入框草稿，输入法组字时的回车不发送", async () => {
  workspace.notices = [reminder]; workspace.draft = "主输入框的草稿"; await tick();
  inputs()[0].props["onUpdate:modelValue"]("  还剩一个片头  "); await tick();
  const preventDefault = vi.fn();
  pressEnter(inputs()[0], true, preventDefault); await tick();
  expect(preventDefault).not.toHaveBeenCalled();
  expect(stream).not.toHaveBeenCalled();
  pressEnter(inputs()[0], false); await tick();
  expect(stream.mock.calls[0][1]).toEqual({ text: "还剩一个片头", request_id: expect.any(String), about });
  expect(workspace.draft).toBe("主输入框的草稿");
  expect(ids()).toEqual([]);
  release(); await tick();
});

test("回复发送期间，其余提醒的快捷按钮、输入框和发送按钮禁用，结束后恢复", async () => {
  workspace.notices = [{ ...reminder, id: "n0", text: "另一条提醒" }, reminder]; await tick();
  button("做完了").props.onClick(); await tick();
  expect(ids()).toEqual(["n1"]);
  expect(all(cards()[0], (n) => n.tag === "button").map((n) => n.props.disabled)).toEqual([undefined, true, true, true, true]);
  expect(inputs()[0].props.disabled).toBe(true);
  release(); await tick();
  expect(all(cards()[0], (n) => n.tag === "button").map((n) => n.props.disabled)).toEqual([undefined, false, false, false, true]);
});

test("回复被服务端 4xx 拒绝时提醒放回原位，没发出去的草稿还在", async () => {
  workspace.notices = [{ ...reminder, id: "n0", text: "另一条提醒" }, reminder]; await tick();
  stream.mockRejectedValueOnce(Object.assign(new Error("提醒已失效"), { status: 404 }));
  inputs()[1].props["onUpdate:modelValue"]("下周给你"); await tick();
  pressEnter(inputs()[1], false); await tick();
  expect(text(root)).toContain("提醒已失效");
  expect(text(root)).toContain("重试");
  expect(ids()).toEqual(["n0", "n1"]);
  expect(inputs()[1].value).toBe("下周给你");
  expect(shown(userTurns()[0])).toEqual(["回复提醒：测试与修改：预计完成时间到了，现在进展如何？", "下周给你"]);
});

test("重试一条回复提醒的消息时带上同样的 about 和请求标识", async () => {
  workspace.notices = [reminder]; await tick();
  button("做完了").props.onClick(); await tick();
  const rid = stream.mock.calls[0][1].request_id;
  receive({ request_id: rid, sequence: 1, type: "error", attempt: 1, data: { code: "model_structure", message: "模型动作无法执行" } });
  receive({ request_id: rid, sequence: 2, type: "done", attempt: 1, data: { status: "failed" } });
  release(); await tick();
  button("重试").props.onClick(); await tick();
  expect(stream.mock.calls[1][1]).toEqual({ text: "做完了", request_id: rid, about });
  expect(userTurns()).toHaveLength(1);
  release(); await tick();
});

test("今日安排里已挂起的时段带 held 类并显示挂起标签", async () => {
  workspace.slots = [slot("a"), slot("b", true)]; await tick();
  const rows = all(root, (n) => String(n.props.class).startsWith("slot-row"));
  expect(rows.map((r) => r.props.class)).toEqual(["slot-row", "slot-row held"]);
  expect(text(rows[0])).not.toContain("挂起");
  expect(text(rows[1])).toContain("挂起");
});

test("今日安排的条目是按钮：点开任务详情后焦点落在关闭按钮上，Esc 关闭并回到原条目", async () => {
  request.mockImplementation(async (path: string, method?: string) => {
    if (path.endsWith("/progress")) return { items: [] };
    if (path.startsWith("/tasks/")) return { ...workspace.tasks[0], id: "t1", title: "剪辑", status: "doing", version: 1 };
    return { configured: true };
  });
  workspace.tasks = [{ id: "t1", title: "剪辑", status: "doing", version: 1, slots: [] } as any];
  workspace.slots = [slot("a")]; await tick();
  const row = all(root, (n) => n.tag === "button" && String(n.props.class).startsWith("slot-row"))[0];
  expect(row).toBeTruthy();
  row.props.onClick({ currentTarget: row }); await tick();
  const dialog = all(root, (n) => n.props.role === "dialog")[0];
  expect(dialog).toBeTruthy();
  const close = all(dialog, (n) => n.tag === "button" && text(n).trim() === "关闭")[0];
  expect(close.focus).toHaveBeenCalled();
  const backdrop = all(root, (n) => n.props.class === "drawer-backdrop")[0];
  backdrop.props.onKeydown({ key: "Escape", stopPropagation() {} }); await tick();
  expect(all(root, (n) => n.props.role === "dialog")).toHaveLength(0);
  expect(row.focus).toHaveBeenCalled();
});

test("图例和日历事件的类名不与样式工具类撞名（fixed 会被当成固定定位）", async () => {
  workspace.slots = [slot("a")];
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
  const page = node("root"), view = renderer.createApp(Calendar);
  view.mount(page); await tick();
  const pills = all(page, (n) => String(n.props.class).split(" ").includes("legend-pill"));
  expect(pills.map(text)).toEqual(["固定约定", "参考安排", "交付", "跟进", "虚线为已挂起"]);
  expect(pills.map((n) => String(n.props.class).split(" ").filter((c: string) => c !== "legend-pill"))).toEqual([
    ["k-fixed"], ["k-ref"], ["k-due"], ["k-follow"], ["k-held"],
  ]);
  expect(grid.options!.events[0].classNames[0]).toBe("kind-reference");
  view.unmount();
});

test("周视图里已挂起的事件带 held 类、标题以挂起开头，日视图列表显示挂起标签", async () => {
  workspace.slots = [slot("a"), slot("b", true)];
  const mount = async (narrow: boolean) => {
    vi.stubGlobal("matchMedia", () => ({ matches: narrow }));
    const page = node("root"), view = renderer.createApp(Calendar);
    view.mount(page); await tick(); return { page, view };
  };
  const week = await mount(false);
  const events = grid.options!.events;
  expect(events[0].title).toBe("剪辑");
  expect(events[0].classNames).not.toContain("held");
  expect(events[1].title).toBe("挂起 剪辑");
  expect(events[1].classNames).toContain("held");
  expect(text(week.page)).toContain("虚线为已挂起");
  week.view.unmount();
  const day = await mount(true);
  const tags = all(day.page, (n) => n.props.class === "tag");
  expect(tags).toHaveLength(1);
  expect(text(tags[0])).toBe("挂起");
  day.view.unmount();
});
