import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { createRenderer, nextTick, reactive } from "vue";
import TaskDetail from "../src/components/TaskDetail.vue";
import type { Status } from "../src/types";

// The same small Vue host as work-chat.test.ts: the real component, no browser needed.
type Node = {
  tag: string; tagName: string; text: string; props: Record<string, any>;
  children: Node[]; parent: Node | null; value: string;
  scrollHeight: number; scrollTop: number; clientHeight: number;
  scrollTo: (...args: number[]) => void; addEventListener: () => void;
  getRootNode: () => { activeElement: null };
};
function node(tag: string, text = ""): Node {
  return { tag, tagName: tag.toUpperCase(), text, props: {}, children: [], parent: null, value: "",
    scrollHeight: 100, scrollTop: 0, clientHeight: 100, scrollTo: vi.fn(), addEventListener() {},
    getRootNode: () => ({ activeElement: null }) };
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
let root: Node;
let app: ReturnType<typeof renderer.createApp>;
const request = vi.hoisted(() => vi.fn());
vi.mock("../src/store", () => ({ useWorkspace: () => workspace }));
vi.mock("../src/api", () => ({ api: request, errorText: (e: Error) => e.message }));
// This file is compiled in web mode (vitest.config.ts) so the component renders like it does in the app.

const base = { id: "t1", title: "长安夜巡所有片段生成", status: "doing", version: 3, due_at: null, due_date: "2026-11-29",
  description: "", remaining_minutes: null, estimated_minutes: null, estimate_group: null, follow_up_at: null,
  constraint_note: null, immovable: false, created_at: "2026-11-26T01:00:00Z", updated_at: "2026-11-27T02:10:00Z", expected_end: null };
const entry = { id: "p1", status: "doing", note: "镜头素材已完成，还没有进行剪辑", actual_minutes: null,
  created_at: "2026-11-27T02:10:00+00:00" };

function all(n: Node, predicate: (n: Node) => boolean): Node[] {
  return [...(predicate(n) ? [n] : []), ...n.children.flatMap((c) => all(c, predicate))];
}
const text = (n: Node): string => n.text + n.children.map(text).join("");
const tick = async () => { for (let i = 0; i < 6; i++) await nextTick(); };
const button = (label: string) => all(root, (n) => n.tag === "button").find((b) => text(b).includes(label));
const patches = () => request.mock.calls.filter(([, method]) => method === "PATCH").map(([, , body]) => body);

beforeEach(async () => {
  vi.stubGlobal("document", { activeElement: null });
  vi.stubGlobal("Document", class {});
  vi.stubGlobal("ShadowRoot", class {});
  workspace = reactive({ tasks: [{ ...base }], slots: [], notices: [], refresh: vi.fn(async () => {}), markRead: vi.fn() });
  request.mockImplementation(async (path: string, method?: string, body?: any) => {
    if (path.endsWith("/progress")) return { items: [entry] };
    if (method === "PATCH") Object.assign(workspace.tasks[0], { status: body.status, version: workspace.tasks[0].version + 1 });
    return workspace.tasks[0];
  });
  root = node("root"); app = renderer.createApp(TaskDetail, { id: "t1" }); app.mount(root); await tick();
});
afterEach(() => { app?.unmount(); vi.clearAllMocks(); vi.unstubAllGlobals(); });

test.each(["doing", "todo", "paused", "waiting"] as Status[])("未完成的任务都有看得见的“标记完成”，点一下就完成（%s）", async (status) => {
  workspace.tasks[0].status = status; await tick();
  const complete = button("标记完成");
  expect(complete).toBeTruthy();
  complete!.props.onClick(); await tick();
  expect(patches().at(-1)).toMatchObject({ status: "done", version: 3 });
  expect(button("重新打开")).toBeTruthy();
  expect(button("标记完成")).toBeUndefined();
  expect(text(root)).toContain("已完成");
});

test("已完成的任务可以重新打开", async () => {
  workspace.tasks[0].status = "done"; workspace.tasks[0].version = 5; await tick();
  expect(button("标记完成")).toBeUndefined();
  button("重新打开")!.props.onClick(); await tick();
  expect(patches().at(-1)).toMatchObject({ status: "todo", version: 5 });
  expect(button("标记完成")).toBeTruthy();
});

test("完成任务不再藏在折叠的更新进展里，展开后可以只保存进展或等待反馈", async () => {
  expect(text(root)).not.toContain("完成任务");
  expect(text(root)).not.toContain("保存进展");
  button("更新进展")!.props.onClick(); await tick();
  expect(text(root)).toContain("保存进展");
  expect(text(root)).toContain("等待反馈");
  expect(text(root)).not.toContain("完成任务");
});

test("保存进展只记录说明和投入，不改状态，并清空输入", async () => {
  button("更新进展")!.props.onClick(); await tick();
  all(root, (n) => n.tag === "textarea")[0].props["onUpdate:modelValue"]("做到一半"); await tick();
  button("保存进展")!.props.onClick(); await tick();
  expect(patches().at(-1)).toMatchObject({ status: "doing", note: "做到一半" });
  expect(all(root, (n) => n.tag === "textarea")[0].value).toBe("");
});

test("分区按钮组按展开/收起语义标注，不用标签页角色；“固定不可动”标签的类名不与工具类撞名", async () => {
  workspace.tasks[0].immovable = true; await tick();
  expect(text(root)).toContain("固定不可动");
  expect(all(root, (n) => n.props.class === "meta-chip is-fixed")).toHaveLength(1);
  expect(all(root, (n) => n.props.role === "tablist")).toHaveLength(0);
  expect(all(root, (n) => n.props.role === "group")).toHaveLength(1);
  button("更新进展")!.props.onClick(); await tick();
  expect(all(root, (n) => n.tag === "button" && text(n).includes("更新进展"))[0].props["aria-expanded"]).toBe(true);
});

test("进展记录每条带时间和状态", async () => {
  button("进展记录")!.props.onClick(); await tick();
  const log = text(all(root, (n) => n.tag === "ul")[0]);
  expect(log).toContain("11月27日");
  expect(log).toContain("10:10");
  expect(log).toContain("进行中");
  expect(log).toContain("镜头素材已完成");
});
