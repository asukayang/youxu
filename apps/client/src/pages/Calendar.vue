<script setup lang="ts">
import PaneDivider from "../components/PaneDivider.vue";
import { computed, ref, watch } from "vue";
import FullCalendar from "@fullcalendar/vue3";
import timeGridPlugin from "@fullcalendar/timegrid";
import zh from "@fullcalendar/core/locales/zh-cn";
import type { CalendarOptions } from "@fullcalendar/core";
import { ChevronLeft, ChevronRight } from "lucide-vue-next";
import TaskDetail from "../components/TaskDetail.vue";
import { useWorkspace } from "../store";
import { addDays, dayLabel, time, weekStart } from "../core";
import { errorText } from "../api";
import type { Slot } from "../types";

const w = useWorkspace(),
  view = ref<"week" | "day">(
    matchMedia("(max-width:720px)").matches ? "day" : "week",
  ),
  selected = ref<Slot>(),
  err = ref(""),
  fc = ref<InstanceType<typeof FullCalendar>>();

async function move(n: number) {
  w.date = addDays(w.date, n * (view.value === "week" ? 7 : 1));
  selected.value = undefined;
  fc.value?.getApi().gotoDate(w.date);
  try {
    await w.refresh();
  } catch (e) {
    err.value = errorText(e);
  }
}

async function goToday() {
  w.date = new Date();
  selected.value = undefined;
  fc.value?.getApi().gotoDate(w.date);
  try {
    await w.refresh();
  } catch (e) {
    err.value = errorText(e);
  }
}

const day = computed(() =>
  w.slots.filter(
    (s) => new Date(s.start).toDateString() === w.date.toDateString(),
  ),
);
const week = computed(() => weekStart(w.date));
const title = computed(() =>
  view.value === "day"
    ? dayLabel(w.date)
    : `${week.value.getMonth() + 1}月${week.value.getDate()}日—${dayLabel(addDays(week.value, 6)).split("周")[0]}`,
);

const options = computed<CalendarOptions>(() => ({
  plugins: [timeGridPlugin],
  initialView: "timeGridWeek",
  initialDate: w.date,
  locale: zh,
  firstDay: 1,
  allDaySlot: true,
  allDayText: "交付",
  headerToolbar: false,
  nowIndicator: true,
  dayHeaderFormat: { weekday: "short", month: "numeric", day: "numeric" },
  slotMinTime: "00:00:00",
  slotMaxTime: "24:00:00",
  scrollTime: "08:00:00",
  slotDuration: "01:00:00",
  slotLabelFormat: { hour: "2-digit", minute: "2-digit", hour12: false },
  height: "100%",
  events: w.slots.map((s) => ({
    id: s.id,
    title:
      (s.held ? "挂起 " : "") +
      (s.kind === "fixed"
        ? "▣ "
        : s.kind === "due"
          ? "⚑ "
          : s.kind === "follow_up"
            ? "○ "
            : "") +
      s.title,
    start: s.start,
    end: s.end || undefined,
    allDay: !s.end && /^\d{4}-\d\d-\d\d$/.test(s.start),
    display: s.end ? "auto" : "list-item",
    // "kind-" keeps the class from colliding with Tailwind utilities such as `.fixed`.
    classNames: [
      `kind-${s.kind}`,
      s.held ? "held" : "",
      selected.value?.id === s.id ? "picked" : "",
    ],
  })),
  eventClick: ({ event }) => {
    selected.value = w.slots.find((s) => s.id === event.id);
    if (selected.value) w.date = new Date(selected.value.start);
  },
  eventDidMount: ({ el, event }) => {
    el.tabIndex = 0;
    el.onkeydown = (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        el.click();
      }
    };
    el.setAttribute("aria-label", event.title);
  },
}));

// The second name is the class on the pill. It must not be a Tailwind utility:
// a pill named "fixed" used to be pulled out of the row as position: fixed and overlap its neighbour.
const legendItems = [
  ["k-fixed", "固定约定"],
  ["k-ref", "参考安排"],
  ["k-due", "交付"],
  ["k-follow", "跟进"],
  ["k-held", "虚线为已挂起"],
] as const;

watch(view, () => {
  fc.value?.getApi().gotoDate(w.date);
});
</script>

<template>
  <div :class="['split', 'calendar', { opened: selected }]">
    <section class="pane">
      <header>
        <h1>日程</h1>
        <div class="switch">
          <button :class="{ active: view === 'day' }" @click="view = 'day'">
            日
          </button>
          <button :class="{ active: view === 'week' }" @click="view = 'week'">
            周
          </button>
        </div>
      </header>

      <div class="cal-toolbar">
        <div class="cal-nav">
          <button aria-label="上一周期" @click="move(-1)">
            <ChevronLeft :size="13" aria-hidden="true" />上一{{
              view === "week" ? "周" : "日"
            }}
          </button>
          <button type="button" class="today-jump" @click="goToday">
            回到今天
          </button>
          <button aria-label="下一周期" @click="move(1)">
            下一{{ view === "week" ? "周" : "日" }}<ChevronRight :size="13" aria-hidden="true" />
          </button>
          <b>{{ title }}</b>
        </div>

        <div class="legend-bar" aria-label="图例">
          <span
            v-for="[cls, label] in legendItems"
            :key="cls"
            :class="['legend-pill', cls]"
          >
            {{ label }}
          </span>
        </div>
      </div>

      <div v-if="view === 'week'" class="calendar-grid">
        <FullCalendar ref="fc" :options="options" />
      </div>

      <div v-else class="timeline">
        <button
          v-for="s in day"
          :key="s.id"
          :class="{ selected: s.id === selected?.id, held: s.held }"
          :data-kind="s.kind"
          @click="selected = s"
        >
          <time>{{ time(s.start) }}</time>
          <span>
            <b>{{ s.title }}{{ s.kind === "fixed" ? "（固定）" : "" }}</b>
            <span v-if="s.held" class="tag">挂起</span>
            <small>
              {{
                s.end
                  ? `${time(s.start)}–${time(s.end)}`
                  : s.kind === "due"
                    ? "交付节点"
                    : "跟进节点"
              }}
            </small>
          </span>
        </button>
        <p v-if="!day.length" class="empty">这一天还没有安排。</p>
      </div>

      <p role="alert" v-if="err" class="error" style="margin-top: 8px">
        {{ err }}
      </p>
    </section>

    <PaneDivider
      panel="calendar"
      label="日程详情宽度"
      side="right"
      :min="220"
      :max="540"
      :reserve="350"
      :fraction="0.26"
    />

    <aside class="aside detail">
      <TaskDetail
        v-if="selected"
        :key="selected.task_id"
        :id="selected.task_id"
        @close="selected = undefined"
      />
      <template v-else>
        <h2>日程详情</h2>
        <p class="subtle" style="margin-top: 4px">
          选择日历中的任一事项，查看关联任务、更新进展或调整时段。
        </p>
      </template>
    </aside>
  </div>
</template>
