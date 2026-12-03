import { test, expect } from "vitest";
import {
  taskInput,
  retryKey,
  weekStart,
  scheduleRange,
  time,
} from "../src/core";
test("仅日期的交付不编造小时或分钟", () =>
  expect(time("2026-11-25")).toBe("当日"));
test("只填名称不会编造交付时刻或耗时", () =>
  expect(
    taskInput({ title: "  报价 ", due: "", minutes: "", note: "" }),
  ).toEqual({
    title: "报价",
    due_date: null,
    remaining_minutes: null,
    description: "",
  }));
test("有日期、分钟时独立传输", () =>
  expect(
    taskInput({
      title: "报价",
      due: "2026-12-02",
      minutes: "90",
      note: "说明",
    }),
  ).toEqual({
    title: "报价",
    due_date: "2026-12-02",
    remaining_minutes: 90,
    description: "说明",
  }));
test("数字控件返回数字时也可以保存", () =>
  expect(
    taskInput({ title: "报价", due: "", minutes: 90, note: "" })
      .remaining_minutes,
  ).toBe(90));
test("相同请求失败后重试复用幂等标识，改写后换标识", () => {
  const key = retryKey();
  const first = key("a");
  expect(key("a")).toBe(first);
  expect(key("b")).not.toBe(first);
});
test("选在周日时仍读取同一周的周一至下周一", () => {
  const d = new Date(2026, 10, 29, 14);
  expect(weekStart(d).getDate()).toBe(23);
  const { from, to } = scheduleRange(d);
  expect(new Date(from).getDate()).toBe(23);
  expect(new Date(to).getDate()).toBe(30);
});
