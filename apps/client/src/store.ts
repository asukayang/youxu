import { ref } from "vue";
import { defineStore } from "pinia";
import { api, shell } from "./api";
import type { Task, Slot, Notice } from "./types";
import { scheduleRange } from "./core";
export const useWorkspace = defineStore("workspace", () => {
  const tasks = ref<Task[]>([]),
    slots = ref<Slot[]>([]),
    notices = ref<Notice[]>([]),
    date = ref(new Date()),
    draft = ref(""),
    epoch = ref(0);
  let load = 0;
  const delivered = new Set<string>();
  async function refresh() {
    const seq = ++load;
    const range = new URLSearchParams(scheduleRange(date.value));
    const [a, b] = await Promise.all([
      api<{ items: Task[] }>("/tasks"),
      api<{ items: Slot[] }>("/schedule?" + range),
    ]);
    if (seq === load) {
      tasks.value = a.items;
      slots.value = b.items;
    }
  }
  async function poll() {
    const version = epoch.value;
    const out = await api<{ items: Notice[] }>("/notifications");
    if (version !== epoch.value) return;
    notices.value = out.items.filter((n) => !n.read_at);
    await Promise.all(
      notices.value
        .filter((n) => n.received_at === null)
        .map((n) =>
          api(`/notifications/${encodeURIComponent(n.id)}/received`, "POST"),
        ),
    );
    if (version !== epoch.value) return;
    for (const n of notices.value) {
      if (!shell() || delivered.has(n.id)) continue;
      delivered.add(n.id);
      try {
        await shell()!.invoke("notify_reminder", {
          id: n.id,
          title: "有序 · 工作提醒",
          body: n.text,
        });
      } catch {
        /* 站内提醒仍保留 */
      }
    }
  }
  async function markRead(id: string) {
    await api(`/notifications/${encodeURIComponent(id)}/read`, "POST");
    await poll();
  }
  function reset() {
    load++;
    epoch.value++;
    tasks.value = [];
    slots.value = [];
    notices.value = [];
    delivered.clear();
    draft.value = "";
    date.value = new Date();
  }
  return {
    tasks,
    slots,
    notices,
    date,
    draft,
    epoch,
    refresh,
    poll,
    markRead,
    reset,
  };
});
