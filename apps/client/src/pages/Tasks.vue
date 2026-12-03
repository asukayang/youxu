<script setup lang="ts">
import PaneDivider from "../components/PaneDivider.vue";
import StatusRing from "../components/StatusRing.vue";
import { computed, ref, onMounted, watch } from "vue";
import { Plus, LockKeyhole, Flag } from "lucide-vue-next";
import { useRoute } from "vue-router";
import { dayLabel, statuses, time } from "../core";
import { useWorkspace } from "../store";
import TaskEditor from "../components/TaskEditor.vue";
import TaskDetail from "../components/TaskDetail.vue";
import type { Task, Status } from "../types";
import { errorText } from "../api";

const w = useWorkspace(),
  route = useRoute(),
  create = ref(route.query.new === "1"),
  selected = ref(""),
  filter = ref<Status | "">(""),
  err = ref(""),
  open = ref(create.value);

const list = computed(() =>
  w.tasks.filter((t) => !filter.value || t.status === filter.value),
);

function countByStatus(s: Status) {
  return w.tasks.filter((t) => t.status === s).length;
}

function nextSlotLabel(taskId: string) {
  const s = w.slots.find((item) => item.task_id === taskId && item.end);
  if (!s) return "";
  return `${dayLabel(s.start)} ${time(s.start)}–${time(s.end!)}`;
}

watch(
  list,
  (l) => {
    if (!l.some((t) => t.id === selected.value))
      selected.value = l[0]?.id || "";
  },
  { immediate: true },
);

onMounted(() => {
  if (typeof route.query.id === "string") {
    selected.value = route.query.id;
    open.value = true;
  }
});

watch(
  () => route.query,
  (q) => {
    if (q.new === "1") {
      create.value = true;
      open.value = true;
    } else if (typeof q.id === "string") {
      selected.value = q.id;
      create.value = false;
      open.value = true;
    }
  },
);

function pick(id: string) {
  selected.value = id;
  create.value = false;
  open.value = true;
}

async function saved(t: Task) {
  create.value = false;
  filter.value = "";
  try {
    await w.refresh();
    pick(t.id);
  } catch (e) {
    err.value = errorText(e);
  }
}
</script>

<template>
  <div :class="['split', 'tasks', { opened: open }]">
    <section class="pane">
      <header>
        <h1>任务</h1>
        <button
          class="primary"
          style="margin-left: auto"
          @click="
            create = true;
            open = true;
          "
        >
          <Plus :size="14" aria-hidden="true" />记录任务
        </button>
      </header>

      <div class="filters" aria-label="按状态筛选">
        <button :class="{ active: !filter }" @click="filter = ''">
          全部
          <span v-if="w.tasks.length" class="filter-count">{{ w.tasks.length }}</span>
        </button>
        <button
          v-for="(label, k) in statuses"
          :key="k"
          :class="{ active: filter === k }"
          @click="filter = k"
        >
          {{ label }}
          <span v-if="countByStatus(k)" class="filter-count">
            {{ countByStatus(k) }}
          </span>
        </button>
      </div>

      <!-- Single-Line Scannable Linear Issue Rows (14px StatusRing + Monospace Trail) -->
      <button
        v-for="t in list"
        :key="t.id"
        class="task-row"
        :class="{
          selected: t.id === selected && !create,
          'is-done': t.status === 'done',
        }"
        @click="pick(t.id)"
      >
        <span class="task-row-lead">
          <StatusRing :status="t.status" />
          <b>{{ t.title }}</b>
        </span>

        <span class="task-row-trail">
          <span v-if="t.immovable" class="meta-chip is-fixed">
            <LockKeyhole :size="11" aria-hidden="true" /> 固定
          </span>
          <span v-if="nextSlotLabel(t.id)" class="meta-chip slot">
            {{ nextSlotLabel(t.id) }}
          </span>
          <span v-else-if="t.follow_up_at" class="meta-chip">
            跟进 {{ time(t.follow_up_at) }}
          </span>
          <span v-if="t.remaining_minutes != null" class="meta-chip mono-box">
            {{ t.remaining_minutes }}m
          </span>
          <span v-if="t.due_at || t.due_date" class="meta-chip due">
            <Flag :size="10" aria-hidden="true" />
            {{ t.due_at ? dayLabel(t.due_at) : t.due_date }}
          </span>
          <span class="sr-status">{{ statuses[t.status] }}</span>
        </span>
      </button>

      <div v-if="!list.length" class="empty">
        <h2>{{ filter ? "没有这个状态的任务" : "还没有任务" }}</h2>
        <p>
          {{
            filter
              ? "切换筛选条件查看其他任务。"
              : "点「记录任务」，只填名称就能保存。"
          }}
        </p>
      </div>

      <p v-if="err" class="error">{{ err }}</p>
    </section>

    <PaneDivider
      panel="tasks"
      label="任务详情宽度"
      side="right"
      :min="260"
      :max="640"
      :reserve="320"
      :fraction="0.39"
    />

    <aside class="aside detail">
      <TaskEditor
        v-if="create"
        @cancel="
          create = false;
          open = false;
        "
        @saved="saved"
      />
      <TaskDetail
        v-else-if="selected"
        :id="selected"
        :key="selected"
        @close="
          open = false;
          selected = '';
        "
      />
      <p v-else class="subtle">选择一项任务查看详情与进展记录</p>
    </aside>
  </div>
</template>
