export function taskInput(f: {
  title: string;
  due: string;
  minutes: string | number;
  note: string;
}) {
  return {
    title: f.title.trim(),
    due_date: f.due || null,
    remaining_minutes: String(f.minutes).trim() ? Number(f.minutes) : null,
    description: f.note.trim(),
  };
}
export function retryKey() {
  let previous: string | undefined,
    id = "";
  return (s: string) => {
    if (s !== previous) {
      id = crypto.randomUUID();
      previous = s;
    }
    return id;
  };
}
export function weekStart(d: Date) {
  const start = new Date(d);
  start.setHours(0, 0, 0, 0);
  start.setDate(start.getDate() - ((start.getDay() + 6) % 7));
  return start;
}
export function addDays(d: Date, n: number) {
  const v = new Date(d);
  v.setDate(v.getDate() + n);
  return v;
}
export function scheduleRange(d: Date) {
  const a = weekStart(d);
  return { from: a.toISOString(), to: addDays(a, 7).toISOString() };
}
export function dayLabel(d: Date | string) {
  return new Date(d).toLocaleDateString("zh-CN", {
    month: "long",
    day: "numeric",
    weekday: "short",
  });
}
export function time(s: string) {
  if (/^\d{4}-\d\d-\d\d$/.test(s)) return "当日";
  return new Date(s).toLocaleTimeString("zh-CN", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}
export const statuses = {
  todo: "待开始",
  doing: "进行中",
  paused: "已暂停",
  waiting: "等待反馈",
  done: "已完成",
} as const;
