<script setup lang="ts">
import { ref, watch, computed } from "vue";
import { vAutosize } from "../autosize";
import { api, errorText } from "../api";
import { useWorkspace } from "../store";
import { dayLabel, statuses, time } from "../core";
import type { Task, Status } from "../types";
import {
  ListChecks,
  CalendarClock,
  History,
  Trash2,
  Check,
  RotateCcw,
  LockKeyhole,
  X,
} from "lucide-vue-next";
import StatusRing from "./StatusRing.vue";
import TaskEditor from "./TaskEditor.vue";

const p = defineProps<{ id: string }>(),
  emit = defineEmits<{ close: [] }>(),
  w = useWorkspace(),
  task = ref<Task>(),
  edit = ref(false),
  panel = ref<"progress" | "schedule" | "history" | null>(null),
  remove = ref(false),
  err = ref(""),
  busy = ref(false),
  note = ref(""),
  follow = ref(""),
  actual = ref(""),
  slotStart = ref(""),
  slotEnd = ref(""),
  kind = ref("reference"),
  log = ref<
    {
      id: string;
      status: Status;
      note?: string;
      actual_minutes?: number;
      created_at: string;
    }[]
  >([]);

const slots = computed(() =>
  w.slots.filter((s) => s.task_id === p.id && s.end),
);

async function load() {
  const id = p.id;
  const [t, l] = await Promise.all([
    api<Task>("/tasks/" + encodeURIComponent(id)),
    api<{ items: typeof log.value }>(
      `/tasks/${encodeURIComponent(id)}/progress`,
    ),
  ]);
  if (id === p.id) {
    task.value = t;
    log.value = l.items;
  }
}

watch(
  () => [p.id, w.tasks.find((t) => t.id === p.id)?.version],
  async () => {
    try {
      await load();
    } catch (e) {
      err.value = errorText(e);
    }
  },
  { immediate: true },
);

async function mutate(action: () => Promise<unknown>, deleting = false) {
  if (busy.value) return;
  busy.value = true;
  err.value = "";
  try {
    await action();
    await w.refresh();
    if (!deleting) await load();
    else emit("close");
  } catch (e) {
    err.value = errorText(e);
    try {
      await load();
    } catch {
      /* 保留任务信息 */
    }
  } finally {
    busy.value = false;
  }
}

async function update(status: Status) {
  await mutate(() =>
    api("/tasks/" + encodeURIComponent(p.id), "PATCH", {
      version: task.value!.version,
      status,
      note: note.value || undefined,
      actual_minutes: actual.value ? Number(actual.value) : undefined,
      follow_up_at:
        status === "waiting" && follow.value
          ? new Date(follow.value).toISOString()
          : undefined,
    }),
  );
  if (!err.value) {
    note.value = "";
    actual.value = "";
    follow.value = "";
  }
}

async function saved(t: Task) {
  edit.value = false;
  task.value = t;
  try {
    await w.refresh();
  } catch (e) {
    err.value = errorText(e);
  }
}

function slot() {
  return mutate(() =>
    api(`/tasks/${encodeURIComponent(p.id)}/slots`, "POST", {
      version: task.value!.version,
      start: new Date(slotStart.value).toISOString(),
      end: new Date(slotEnd.value).toISOString(),
      kind: kind.value,
    }),
  );
}

function removeSlot(sid: string) {
  return mutate(() =>
    api(
      `/tasks/${encodeURIComponent(p.id)}/slots/${encodeURIComponent(sid)}?version=${task.value!.version}`,
      "DELETE",
    ),
  );
}
</script>

<template>
  <button class="back" @click="emit('close')">‹ 返回</button>
  <TaskEditor
    v-if="edit && task"
    :task="task"
    @saved="saved"
    @cancel="edit = false"
  />
  <template v-else-if="task">
    <div class="detail-top">
      <div class="detail-kicker">
        <StatusRing :status="task.status" />
        <span class="kicker-status">{{ statuses[task.status] }}</span>
        <span v-if="task.immovable" class="meta-chip is-fixed">
          <LockKeyhole :size="11" aria-hidden="true" /> 固定不可动
        </span>
      </div>
      <button type="button" class="outline edit-trigger" @click="edit = true">
        编辑
      </button>
    </div>

    <h2 style="margin-top: 8px; font-size: 16px">{{ task.title }}</h2>

    <div class="actions">
      <button
        v-if="['paused', 'todo'].includes(task.status)"
        class="outline"
        :disabled="busy"
        @click="update('doing')"
      >
        开始任务
      </button>
      <button
        v-if="task.status === 'doing'"
        class="outline"
        :disabled="busy"
        @click="update('paused')"
      >
        暂停任务
      </button>
      <button
        v-if="task.status === 'waiting'"
        class="outline"
        :disabled="busy"
        @click="update('todo')"
      >
        恢复待开始
      </button>
      <button
        v-if="task.status !== 'done'"
        class="complete"
        :disabled="busy"
        @click="update('done')"
      >
        <Check :size="14" aria-hidden="true" />标记完成
      </button>
      <button
        v-else
        class="complete reopen"
        :disabled="busy"
        @click="update('todo')"
      >
        <RotateCcw :size="14" aria-hidden="true" />重新打开
      </button>
    </div>

    <dl>
      <div>
        <dt>状态</dt>
        <dd>{{ statuses[task.status] }}</dd>
      </div>
      <div>
        <dt>交付期限</dt>
        <dd>
          {{
            task.due_at
              ? dayLabel(task.due_at) + " " + time(task.due_at)
              : task.due_date || "未设置"
          }}
        </dd>
      </div>
      <div>
        <dt>预计耗时</dt>
        <dd>
          {{
            task.remaining_minutes == null
              ? "耗时未知"
              : `预计耗时 ${task.remaining_minutes} 分钟`
          }}
        </dd>
      </div>
      <div v-if="task.follow_up_at">
        <dt>跟进时间</dt>
        <dd>{{ dayLabel(task.follow_up_at) }} {{ time(task.follow_up_at) }}</dd>
      </div>
      <div v-else-if="task.constraint_note">
        <dt>限制说明</dt>
        <dd>{{ task.constraint_note }}</dd>
      </div>
    </dl>

    <div v-for="s in slots" :key="s.id" class="slot-info">
      <span>
        {{ dayLabel(s.start) }} {{ time(s.start) }}–{{ time(s.end!) }}
        {{ s.kind === "fixed" ? "（固定）" : "" }}
        <span v-if="s.held" class="tag">挂起</span>
      </span>
      <button
        type="button"
        class="slot-remove"
        :disabled="busy"
        title="移除此时段"
        aria-label="移除此时段"
        @click="removeSlot(s.id)"
      >
        <X :size="13" />
      </button>
    </div>

    <p v-if="task.description" class="task-desc">{{ task.description }}</p>

    <!-- Single-Open Underline Tabs (Progressive Disclosure) -->
    <section class="task-tools" aria-label="任务操作">
      <!-- One section open at a time, or none: expand/collapse semantics, not tabs. -->
      <div class="seg-tabs" role="group" aria-label="任务详情分区">
        <button
          v-if="task.status !== 'done'"
          type="button"
          class="seg-tab"
          :class="{ active: panel === 'progress' }"
          :aria-expanded="panel === 'progress'"
          @click="panel = panel === 'progress' ? null : 'progress'"
        >
          <ListChecks :size="13" aria-hidden="true" />更新进展
        </button>
        <button
          v-if="!['done', 'waiting'].includes(task.status)"
          type="button"
          class="seg-tab"
          :class="{ active: panel === 'schedule' }"
          :aria-expanded="panel === 'schedule'"
          @click="panel = panel === 'schedule' ? null : 'schedule'"
        >
          <CalendarClock :size="13" aria-hidden="true" />安排执行时段
        </button>
        <button
          type="button"
          class="seg-tab"
          :class="{ active: panel === 'history' }"
          :aria-expanded="panel === 'history'"
          @click="panel = panel === 'history' ? null : 'history'"
        >
          <History :size="13" aria-hidden="true" />进展记录
          <small>{{ log.length }}</small>
        </button>
      </div>

      <div v-if="panel === 'progress' && task.status !== 'done'" class="tool-body">
        <label>进展说明<textarea v-autosize v-model="note" rows="2" placeholder="记录已完成内容或待推进事项…" /></label>
        <div class="tool-inline-grid">
          <label>实际投入（分钟）<input v-model="actual" type="number" min="0" placeholder="选填" /></label>
          <label>跟进时间（选填）<input v-model="follow" type="datetime-local" /></label>
        </div>
        <div class="tool-actions">
          <button class="primary" :disabled="busy" @click="update(task.status)">
            保存进展
          </button>
          <button class="outline" :disabled="busy" @click="update('waiting')">
            等待反馈
          </button>
        </div>
      </div>

      <form
        v-if="panel === 'schedule' && !['done', 'waiting'].includes(task.status)"
        class="tool-body"
        @submit.prevent="slot"
      >
        <label>开始时间<input v-model="slotStart" type="datetime-local" required /></label>
        <label>结束时间<input v-model="slotEnd" type="datetime-local" required /></label>
        <label>
          时段类型
          <select v-model="kind">
            <option value="reference">参考安排</option>
            <option value="fixed">固定约定</option>
          </select>
        </label>
        <div class="tool-actions">
          <button class="primary" :disabled="busy">保存时段</button>
        </div>
      </form>

      <div v-if="panel === 'history'" class="tool-body">
        <ul v-if="log.length" class="progress-log">
          <li v-for="l in log" :key="l.id">
            <small class="log-time">
              {{ dayLabel(l.created_at) }} {{ time(l.created_at) }}
            </small>
            <b>{{ statuses[l.status] }}</b>
            <span v-if="l.actual_minutes != null" class="log-minutes">
              实际 {{ l.actual_minutes }} 分钟
            </span>
            <p v-if="l.note">{{ l.note }}</p>
          </li>
        </ul>
        <p v-else class="subtle">暂无进展记录</p>
      </div>
    </section>

    <div class="delete-area">
      <button v-if="!remove" class="danger-link" @click="remove = true">
        <Trash2 :size="13" aria-hidden="true" /> 删除任务
      </button>
      <div v-else class="delete-confirm" role="alert">
        <p>确定删除「{{ task.title }}」及相关安排？</p>
        <div style="display: flex; gap: 8px; margin-top: 6px">
          <button
            class="danger-solid"
            :disabled="busy"
            @click="
              mutate(
                () =>
                  api(
                    '/tasks/' +
                      encodeURIComponent(id) +
                      '?version=' +
                      task!.version,
                    'DELETE',
                  ),
                true,
              )
            "
          >
            确认删除
          </button>
          <button class="outline" @click="remove = false">取消</button>
        </div>
      </div>
    </div>
  </template>
  <p v-if="err" class="error" role="alert">{{ err }}</p>
</template>

<style scoped>
.detail-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.detail-kicker {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
}
.kicker-status {
  font-size: var(--fs-xs);
  font-weight: 600;
  color: var(--ink-secondary);
}
.edit-trigger {
  min-height: 26px;
  padding: 2px 9px;
}
.task-desc {
  margin: 10px 0;
  padding: 8px 10px;
  border-radius: 6px;
  background: var(--surface-soft);
  color: var(--ink-secondary);
  font-size: var(--fs-small);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.slot-remove {
  padding: 2px;
  min-height: 22px;
  color: currentColor;
  opacity: 0.7;
}
.slot-remove:hover {
  opacity: 1;
}
.task-tools {
  margin-top: 18px;
}
.seg-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  border-bottom: 1px solid var(--line);
}
.seg-tab {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 6px 2px 9px;
  margin-bottom: -1px;
  border-radius: 0;
  border-bottom: 2px solid transparent;
  font-size: var(--fs-small);
  font-weight: 540;
  color: var(--muted);
}
.seg-tab:hover:not(:disabled) {
  background: transparent;
  color: var(--ink);
}
.seg-tab.active {
  background: transparent;
  color: var(--ink);
  border-bottom-color: var(--accent);
  font-weight: 620;
}
.seg-tab small {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  font-size: 10.5px;
  opacity: 0.75;
}
.tool-body {
  display: grid;
  gap: 12px;
  margin-top: 14px;
  padding: 4px 0 8px;
  min-width: 0;
}
.tool-inline-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
.tool-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.progress-log {
  margin: 0 0 0 4px;
  padding: 0 0 0 12px;
  border-left: 1.5px solid var(--line-strong);
  list-style: none;
}
.progress-log li + li {
  margin-top: 12px;
}
.progress-log p,
.delete-confirm p,
h2 {
  overflow-wrap: anywhere;
}
.log-time {
  display: block;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
  margin-bottom: 2px;
}
.progress-log b {
  margin-right: 6px;
  font-size: var(--fs-small);
}
.log-minutes {
  color: var(--muted);
  font-size: var(--fs-xs);
}
.complete {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  min-height: var(--ctrl-height);
  padding: 5px 11px;
  border-radius: 6px;
  background: #059669;
  color: #ffffff;
  font-size: var(--fs-small);
  font-weight: 600;
}
.complete:hover:not(:disabled) {
  background: #047857;
}
.complete.reopen {
  background: var(--surface-elevated);
  border: 1px solid var(--line-strong);
  color: var(--ink-secondary);
}
.delete-area {
  margin-top: 20px;
  padding-top: 12px;
  border-top: 1px solid var(--line);
}
.danger-link {
  color: var(--danger-ink);
  font-size: var(--fs-xs);
  padding: 4px 6px;
}
.danger-solid {
  background: #e11d48;
  color: #ffffff;
  font-size: var(--fs-xs);
  font-weight: 600;
  padding: 5px 11px;
  border-radius: 6px;
}
.delete-confirm {
  padding: 10px 12px;
  border-radius: 8px;
  border: 1px solid var(--danger-border);
  background: var(--danger-bg);
  font-size: var(--fs-small);
}
@media (max-width: 720px) {
  .seg-tab,
  .delete-area button {
    min-height: 40px;
  }
}
</style>
