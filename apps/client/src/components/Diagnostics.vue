<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { Download, RefreshCw } from "lucide-vue-next";
import { api, errorText, shell } from "../api";
import type { DiagnosticEntry, DiagnosticList } from "../types";

const props = defineProps<{ localOnly?: boolean }>();
const route = useRoute();
const trace = ref(String(route.query.trace_id || "")),
  level = ref(""),
  module = ref("");
const source = ref(props.localOnly ? "desktop" : "server"),
  ascending = ref(!!trace.value),
  busy = ref(false);
const items = ref<DiagnosticEntry[]>([]),
  error = ref(""),
  notice = ref("");
const desktop = !!shell();

const labels: Record<string, string> = {
  "chat.accepted": "收到对话",
  "chat.started": "开始处理对话",
  "chat.stage": "处理阶段",
  "chat.replayed": "恢复已有对话",
  "chat.succeeded": "修改已提交",
  "chat.failed": "对话处理失败",
  "action.validation_failed": "动作字段校验失败",
  "action.validated": "动作校验通过",
  "model.started": "调用模型",
  "model.connected": "模型连接已建立",
  "model.first_chunk": "收到模型首个分片",
  "model.completed": "模型回复完成",
  "model.failed": "模型调用失败",
  "model.incomplete": "模型回复未完整结束",
  "http.completed": "接口请求完成",
  "http.unhandled": "服务未处理异常",
  "request.rejected": "请求被拒绝",
  "database.failed": "数据库异常",
  "worker.failed": "提醒服务异常",
  "client.error": "页面运行异常",
  "chat.submitted": "发送消息",
  "chat.disconnected": "对话连接中断",
  "chat.recovered": "对话状态已恢复",
  "chat.stream_open": "打开流式通道",
  "chat.first_event": "收到首个事件",
  "chat.stream_closed": "流式通道结束",
  "native.started": "桌面请求开始",
  "native.completed": "桌面请求完成",
  "native.failed": "桌面请求失败",
};

const display = computed(() =>
  items.value
    .filter(
      (e) =>
        (!trace.value ||
          trace.value === e.trace_id ||
          trace.value === e.http_request_id) &&
        (!level.value || e.level === level.value) &&
        (!module.value || e.module === module.value),
    )
    .sort((a, b) =>
      ascending.value
        ? a.timestamp.localeCompare(b.timestamp)
        : b.timestamp.localeCompare(a.timestamp),
    ),
);

watch(
  () => route.query.trace_id,
  (value) => {
    trace.value = String(value || "");
    ascending.value = !!value;
    void load();
  },
);

async function load() {
  busy.value = true;
  error.value = "";
  notice.value = "";
  try {
    const params = new URLSearchParams({
      limit: "500",
      order: ascending.value ? "asc" : "desc",
    });
    if (trace.value) params.set("trace_id", trace.value);
    if (level.value) params.set("level", level.value);
    if (module.value) params.set("module", module.value);
    const result =
      source.value === "desktop"
        ? await shell()!.invoke<DiagnosticList>("diagnostic_read", {})
        : await api<DiagnosticList>("/diagnostics/logs?" + params);
    items.value = result.items;
    if (!result.storage_available)
      notice.value = "日志目录不可用，当前只输出到服务控制台。";
    else if (result.truncated)
      notice.value = "仅显示当前检索窗口内的部分日志，可填写编号或选择级别后重新查询。";
  } catch (e) {
    error.value = errorText(e);
  } finally {
    busy.value = false;
  }
}

async function exportLogs() {
  error.value = "";
  const selected = display.value;
  try {
    if (shell()) {
      const path = await shell()!.invoke<string>("diagnostic_export", {
        items: selected,
      });
      notice.value = "已导出到：" + path;
    } else {
      const blob = new Blob(
        [JSON.stringify({ exported_at: new Date().toISOString(), items: selected }, null, 2)],
        { type: "application/json" },
      );
      const url = URL.createObjectURL(blob),
        a = document.createElement("a");
      a.href = url;
      a.download = "youxu-diagnostics-" + Date.now() + ".json";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
  } catch (e) {
    error.value = errorText(e);
  }
}

const formatted = (entry: DiagnosticEntry) => JSON.stringify(entry.fields, null, 2);
onMounted(load);
</script>

<template>
  <!-- Sheet 05B: Daylight Eye-Friendly Trace Explorer -->
  <div class="diagnostics">
    <div class="diag-header">
      <div>
        <h2>调试与日志</h2>
        <p class="muted" style="font-size: var(--fs-small); margin-top: 2px">
          按 trace_id 或错误编号定位整次流式对话、动作校验与桌面原生通道记录。
        </p>
      </div>
      <button
        type="button"
        class="outline"
        :disabled="!display.length || busy"
        @click="exportLogs"
      >
        <Download :size="13" aria-hidden="true" /> 导出当前结果
      </button>
    </div>

    <form class="log-filters" @submit.prevent="load">
      <label class="trace-filter">
        错误／对话编号
        <input
          v-model.trim="trace"
          class="mono"
          placeholder="粘贴 trace_id，或留空查看近期日志"
        />
      </label>
      <label>
        级别
        <select v-model="level">
          <option value="">全部</option>
          <option>INFO</option>
          <option>WARNING</option>
          <option>ERROR</option>
        </select>
      </label>
      <label>
        模块
        <select v-model="module">
          <option value="">全部</option>
          <option
            v-for="m in ['api', 'chat', 'model', 'database', 'worker', 'web', 'desktop']"
            :key="m"
          >
            {{ m }}
          </option>
        </select>
      </label>
      <label v-if="desktop && !localOnly">
        来源
        <select v-model="source">
          <option value="server">服务端</option>
          <option value="desktop">本机桌面</option>
        </select>
      </label>
      <button class="primary" :disabled="busy">
        <RefreshCw :size="13" aria-hidden="true" />
        {{ busy ? "正在查询…" : "查询 / 刷新" }}
      </button>
    </form>

    <div class="log-toolbar">
      <label>
        <input v-model="ascending" type="checkbox" /> 按时间正序
      </label>
      <span class="chip mono">{{ display.length }} 条记录</span>
    </div>

    <p v-if="error" role="alert" class="error">{{ error }}</p>
    <p v-if="notice" role="status" class="hint">{{ notice }}</p>
    <p v-if="!busy && !error && !display.length" class="empty-log">
      当前条件下没有日志。日志模块启用后的操作才会留下记录。
    </p>

    <div class="log-list">
      <details
        v-for="entry in display"
        :key="entry.id"
        class="log-entry"
        :class="entry.level.toLowerCase()"
      >
        <summary>
          <time>{{
            new Date(entry.timestamp).toLocaleString("zh-CN", { hour12: false })
          }}</time>
          <span class="log-level">{{ entry.level }}</span>
          <span class="log-module">{{ entry.module }}</span>
          <b>{{ labels[entry.event] || entry.event }}</b>
          <span v-if="entry.fields.stage" class="log-stage">
            {{ entry.fields.stage }}
          </span>
        </summary>
        <div class="log-detail">
          <div class="log-detail-bar">
            <span class="mono">
              trace_id: {{ entry.trace_id || "—" }} · req_id:
              {{ entry.http_request_id || "—" }}
            </span>
            <button
              v-if="entry.trace_id"
              type="button"
              class="outline"
              @click="
                trace = entry.trace_id!;
                ascending = true;
                load();
              "
            >
              查看整次操作
            </button>
          </div>
          <pre>{{ formatted(entry) }}</pre>
        </div>
      </details>
    </div>
  </div>
</template>

<style scoped>
.diagnostics {
  max-width: 980px;
}
.mono {
  font-family: var(--font-mono);
}
.diag-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.log-filters {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 14px;
  padding: 12px 14px;
  border-radius: 8px;
  background: var(--surface-card);
  border: 1px solid var(--stage-border);
  align-items: end;
}
.log-filters label {
  display: grid;
  gap: 4px;
  font-size: var(--fs-xs);
  min-width: 96px;
}
.log-filters .trace-filter {
  flex: 1;
  min-width: 210px;
}
.log-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin: 10px 0;
  font-size: var(--fs-xs);
  color: var(--muted);
}
.log-toolbar label {
  display: inline-flex;
  flex-direction: row;
  align-items: center;
  gap: 5px;
  cursor: pointer;
}
.log-toolbar input {
  width: auto;
}
.log-list {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.log-entry {
  background: var(--surface-card);
  border: 1px solid var(--stage-border);
  border-left: 2.5px solid #94a3b8;
  border-radius: 8px;
  padding: 8px 12px;
}
.log-entry.info {
  border-left-color: #0284c7;
}
.log-entry.warning {
  border-left-color: #d97706;
}
.log-entry.error {
  border-left-color: #e11d48;
  background: var(--surface-card);
  color: var(--ink);
}
.log-entry summary {
  display: flex;
  align-items: center;
  gap: 10px;
  cursor: pointer;
  font-size: var(--fs-small);
  flex-wrap: wrap;
}
.log-entry summary b {
  font-weight: 560;
  color: var(--ink);
}
.log-entry time {
  color: var(--muted);
  font-family: var(--font-mono);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}
.log-level {
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--ref-bg);
  color: var(--ref-sub);
}
.warning .log-level {
  background: var(--paused-bg);
  color: var(--paused-ink);
}
.error .log-level {
  background: var(--danger-bg);
  color: var(--danger-ink);
}
.log-module {
  font-family: var(--font-mono);
  color: var(--accent);
  font-size: 11px;
  min-width: 50px;
}
.log-stage {
  font-family: var(--font-mono);
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--surface-soft);
  color: var(--muted);
  font-size: 10.5px;
}
.log-detail {
  padding: 10px 0 2px;
  border-top: 1px solid var(--line-row);
  margin-top: 8px;
}
.log-detail-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 11px;
  color: var(--muted);
  margin-bottom: 6px;
}
.log-detail-bar button {
  min-height: 25px;
  padding: 2px 8px;
  font-size: 11px;
}
/* Daylight Eye-Friendly Code Surface (#f8fafc in light, #0b0d12 in dark) */
.log-detail pre {
  background: var(--code-bg);
  color: var(--code-ink);
  border: 1px solid var(--code-border);
  padding: 10px 12px;
  border-radius: 6px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font: 11.5px/1.55 var(--font-mono);
  max-height: 360px;
  overflow: auto;
  margin: 0;
}
.empty-log {
  color: var(--muted);
  padding: 28px 0;
  text-align: center;
}
</style>
