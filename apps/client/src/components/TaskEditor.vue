<script setup lang="ts">
import { reactive, ref } from "vue";
import { vAutosize } from "../autosize";
import { Flag, Clock, X } from "lucide-vue-next";
import { statuses, taskInput, retryKey } from "../core";
import { api, ApiError, errorText } from "../api";
import StatusRing from "./StatusRing.vue";
import type { Task } from "../types";

const p = defineProps<{ task?: Task; modal?: boolean }>(),
  emit = defineEmits<{ saved: [Task]; cancel: [] }>(),
  base = ref(p.task?.version),
  f = reactive({
    title: p.task?.title || "",
    due: p.task?.due_date || "",
    minutes: p.task?.remaining_minutes?.toString() || "",
    note: p.task?.description || "",
  }),
  busy = ref(false),
  err = ref(""),
  key = retryKey();

async function save() {
  busy.value = true;
  err.value = "";
  const data = taskInput(f);
  try {
    const t = p.task
      ? await api<Task>(`/tasks/${encodeURIComponent(p.task.id)}`, "PATCH", {
          ...data,
          version: base.value,
        })
      : await api<Task>("/tasks", "POST", {
          ...data,
          request_id: key(JSON.stringify(data)),
        });
    emit("saved", t);
  } catch (e) {
    err.value = errorText(e);
    if (e instanceof ApiError && e.status === 409 && p.task) {
      try {
        const current = await api<Task>(
          `/tasks/${encodeURIComponent(p.task.id)}`,
        );
        base.value = current.version;
        err.value += ` 当前名称：${current.title}。草稿已保留，核对后再保存。`;
      } catch (x) {
        err.value += errorText(x);
      }
    }
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <!-- Sheet 04A: Linear Borderless Title/Note Canvas + Bottom Inline Property Pills -->
  <form :class="['linear-composer-form', { 'is-modal': modal }]" @submit.prevent="save">
    <div class="composer-top">
      <div class="crumb-badge">
        <span>有序</span>
        <span aria-hidden="true">›</span>
        <h2>{{ task ? "编辑任务" : "记录任务" }}</h2>
      </div>
      <button
        type="button"
        class="close-icon"
        aria-label="关闭"
        :disabled="busy"
        @click="emit('cancel')"
      >
        <X :size="15" />
      </button>
    </div>

    <div class="composer-canvas">
      <label class="borderless-field">
        <span class="sr-label">事项名称</span>
        <input
          v-model="f.title"
          class="borderless-title"
          placeholder="事项名称（要做什么？）"
          required
          autofocus
          maxlength="300"
        />
      </label>

      <label class="borderless-field">
        <span class="sr-label">备注（选填）</span>
        <textarea
          v-autosize
          v-model="f.note"
          class="borderless-note"
          rows="3"
          placeholder="添加备注说明或已知限制…（选填，可直接留空回车保存）"
        />
      </label>

      <!-- Inline Property Pills Bar -->
      <div class="inline-pills" aria-label="选填属性">
        <span class="prop-pill is-static">
          <StatusRing :status="task?.status || 'todo'" />
          {{ task ? statuses[task.status] : "待开始" }}
        </span>

        <label class="prop-pill" :class="{ filled: !!f.due }">
          <Flag :size="12" aria-hidden="true" />
          <span class="sr-label">交付日期（选填）</span>
          <input v-model="f.due" type="date" />
        </label>

        <label class="prop-pill" :class="{ filled: !!f.minutes }">
          <Clock :size="12" aria-hidden="true" />
          <span class="sr-label">预计耗时（选填，分钟）</span>
          <input
            v-model="f.minutes"
            type="number"
            min="1"
            step="1"
            placeholder="预计分钟"
            class="minutes-pill-input"
          />
          <span v-if="f.minutes" class="unit">m</span>
        </label>
      </div>

      <p v-if="err" role="alert" class="error" style="margin-top: 8px">{{ err }}</p>
    </div>

    <!-- Warm-Mica Command Bar Footer -->
    <div class="composer-footer">
      <span class="footer-hint">只填事项名称即可保存，其余属性随时后补</span>
      <div class="footer-btns">
        <button
          type="button"
          class="outline"
          :disabled="busy"
          @click="emit('cancel')"
        >
          取消
        </button>
        <button class="primary" :disabled="busy || !f.title.trim()">
          {{ busy ? "正在保存…" : "保存任务" }}
        </button>
      </div>
    </div>
  </form>
</template>

<style scoped>
.linear-composer-form {
  display: flex;
  flex-direction: column;
  background: var(--surface-elevated);
  border: 1px solid var(--stage-border);
  border-radius: 10px;
  overflow: hidden;
}
.linear-composer-form.is-modal {
  border: 0;
  border-radius: 0;
}
.composer-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 18px 6px;
}
.crumb-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border-radius: 5px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 11px;
  font-weight: 600;
}
.crumb-badge h2 {
  font-size: 11px;
  font-weight: 600;
  color: inherit;
}
.close-icon {
  padding: 4px;
  color: var(--muted);
}
.composer-canvas {
  padding: 8px 18px 16px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.sr-label {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}
.borderless-field {
  position: relative;
  margin: 0;
}
.borderless-title {
  border: 0 !important;
  background: transparent !important;
  box-shadow: none !important;
  padding: 4px 0 !important;
  font-size: 16.5px !important;
  font-weight: 640 !important;
  color: var(--ink);
  min-height: 32px !important;
}
.borderless-title::placeholder {
  color: var(--subtle-ink);
  font-weight: 550;
}
.borderless-note {
  border: 0 !important;
  background: transparent !important;
  box-shadow: none !important;
  padding: 2px 0 !important;
  font-size: var(--fs-body) !important;
  color: var(--ink-secondary);
  resize: none;
  min-height: 60px !important;
}
.borderless-note::placeholder {
  color: var(--subtle-ink);
}
.inline-pills {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  padding-top: 8px;
}
.prop-pill {
  position: relative;
  display: inline-flex;
  flex-direction: row;
  align-items: center;
  gap: 5px;
  height: 27px;
  padding: 0 9px;
  border-radius: 5px;
  background: var(--surface-subtle);
  border: 1px solid var(--line-strong);
  color: var(--ink-secondary);
  font-size: 11.5px;
  font-weight: 530;
  cursor: pointer;
}
.prop-pill.is-static {
  cursor: default;
}
.prop-pill.filled {
  background: var(--accent-soft);
  border-color: rgba(79, 70, 229, 0.28);
  color: var(--accent);
}
.prop-pill input {
  border: 0 !important;
  background: transparent !important;
  box-shadow: none !important;
  padding: 0 !important;
  min-height: 24px !important;
  height: 24px;
  font-size: 11.5px !important;
  color: inherit;
  width: auto;
}
.minutes-pill-input {
  width: 64px !important;
  font-family: var(--font-mono);
}
.unit {
  font-family: var(--font-mono);
  font-size: 11px;
}
.composer-footer {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 11px 18px;
  background: var(--surface-subtle);
  border-top: 1px solid var(--line);
}
.footer-hint {
  font-size: 11.5px;
  color: var(--subtle-ink);
}
.footer-btns {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-left: auto;
}
</style>
