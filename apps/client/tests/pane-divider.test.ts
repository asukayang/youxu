import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { createRenderer, h, nextTick } from "vue";
import PaneDivider from "../src/components/PaneDivider.vue";

// Same small Vue host as the other component tests; this file is compiled in web mode (vitest.config.ts).
type Node = {
  tag: string; tagName: string; text: string; props: Record<string, any>;
  children: Node[]; parent: Node | null; dataset: Record<string, string>;
  style: { setProperty: ReturnType<typeof vi.fn> }; clientWidth: number;
  focus: ReturnType<typeof vi.fn>; setPointerCapture: ReturnType<typeof vi.fn>;
  get parentElement(): Node | undefined;
};
function node(tag: string, text = ""): Node {
  return {
    tag, tagName: tag.toUpperCase(), text, props: {}, children: [], parent: null, dataset: {},
    style: { setProperty: vi.fn() }, clientWidth: 0, focus: vi.fn(), setPointerCapture: vi.fn(),
    get parentElement() { return this.parent ?? undefined; },
  };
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
let root: Node;
let app: ReturnType<typeof renderer.createApp>;
let handle: Node;
const find = (n: Node, predicate: (n: Node) => boolean): Node[] =>
  [...(predicate(n) ? [n] : []), ...n.children.flatMap((c) => find(c, predicate))];
const width = () => root.style.setProperty.mock.calls.at(-1)?.[1];
// Width changes go through a reactive effect, so let the interface settle before reading.
const settle = async () => { for (let i = 0; i < 3; i++) await nextTick(); };

beforeEach(async () => {
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  root = node("root"); root.clientWidth = 1000;
  app = renderer.createApp({
    setup: () => () => h(PaneDivider, { panel: "nav", label: "主导航宽度", side: "left", min: 64, max: 320, reserve: 540, fraction: 0.14 }),
  });
  app.mount(root);
  await settle();
  handle = find(root, (n) => n.props.class === "pane-divider")[0];
});
afterEach(() => { app?.unmount(); vi.unstubAllGlobals(); vi.clearAllMocks(); });

test("默认宽度按比例计算并写入布局变量", () => {
  expect(width()).toBe("140px");
});

test("鼠标拖动后分隔条记得这次聚焦来自鼠标，因此不留下聚焦高亮；用键盘调整时恢复", async () => {
  handle.props.onPointerdown({ button: 0, isPrimary: true, pointerId: 7, clientX: 140, currentTarget: handle, preventDefault() {} });
  expect(handle.focus).toHaveBeenCalled();
  expect(handle.dataset.pointer).toBe("");
  handle.props.onPointermove({ pointerId: 7, clientX: 170 });
  await settle();
  expect(width()).toBe("170px");
  handle.props.onPointerup({ pointerId: 7, currentTarget: handle });
  // The handle keeps focus (so the arrow keys still work) but is marked as pointer-focused.
  expect(handle.dataset.pointer).toBe("");
  handle.props.onKeydown({ key: "ArrowRight", currentTarget: handle, preventDefault() {} });
  await settle();
  expect(handle.dataset.pointer).toBeUndefined();
  expect(width()).toBe("186px");
  handle.props.onBlur({ currentTarget: handle });
  expect(handle.dataset.pointer).toBeUndefined();
});

test("拖动范围受最小值和最大值限制，松开后记住宽度", async () => {
  handle.props.onPointerdown({ button: 0, isPrimary: true, pointerId: 1, clientX: 140, currentTarget: handle, preventDefault() {} });
  handle.props.onPointermove({ pointerId: 1, clientX: -500 });
  await settle();
  expect(width()).toBe("64px");
  handle.props.onPointermove({ pointerId: 1, clientX: 5000 });
  await settle();
  expect(width()).toBe("320px");
  const saved = vi.fn();
  vi.stubGlobal("localStorage", { setItem: saved, getItem: () => null });
  handle.props.onLostpointercapture({ pointerId: 1, currentTarget: handle });
  expect(saved).toHaveBeenCalledWith("youxu.layout.nav.width", "320");
});

test("键盘可调到两端：Home 到最小值，Shift+方向键步幅更大", async () => {
  const press = (key: string, shiftKey = false) => handle.props.onKeydown({ key, shiftKey, currentTarget: handle, preventDefault() {} });
  press("Home"); await settle(); expect(width()).toBe("64px");
  press("ArrowRight", true); await settle(); expect(width()).toBe("112px");
  press("End"); await settle(); expect(width()).toBe("320px");
  press("ArrowLeft"); await settle(); expect(width()).toBe("304px");
});
