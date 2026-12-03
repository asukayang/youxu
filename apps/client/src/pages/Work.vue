<script setup lang="ts">
import PaneDivider from "../components/PaneDivider.vue";
import { vAutosize } from "../autosize";
import TaskDetail from "../components/TaskDetail.vue";
import StatusRing from "../components/StatusRing.vue";
import { ref, reactive, computed, onMounted, onBeforeUnmount, nextTick } from "vue";
import { SendHorizontal, LockKeyhole, ChevronDown, Sparkles } from "lucide-vue-next";
import { api, errorText } from "../api";
import { useWorkspace } from "../store";
import { dayLabel, time } from "../core";
import { chatStream } from "../chatStream";
import { report, errorFrames } from "../diagnostics";
import type {
  About,
  Chat,
  ChatEvent,
  ChatMessage,
  ChatRequest,
  ChatRun,
  ChatResult,
  Model,
  Notice,
  Slot,
} from "../types";

const w = useWorkspace(),
  messages = ref<ChatMessage[]>([]),
  busy = ref(false),
  err = ref(""),
  ready = ref<boolean | null>(null),
  modelLabel = ref(""),
  loaded = ref(false),
  expanded = ref(false),
  inspectTaskId = ref(""),
  drawerClose = ref<HTMLButtonElement>(),
  drawerOrigin = ref<HTMLElement | null>(null),
  log = ref<HTMLElement>(),
  elapsed = ref(0),
  connection = ref("");

let controller: AbortController | undefined;
let disposed = false;
let started = Date.now();
const ticker = setInterval(() => {
  elapsed.value = Math.floor((Date.now() - started) / 1000);
}, 1000);

onBeforeUnmount(() => {
  disposed = true;
  controller?.abort();
  clearInterval(ticker);
});

const stages: Record<string, string> = {
  accepted: "已接收，正在准备",
  context: "正在读取任务和对话上下文",
  thinking: "正在分析",
  validating: "正在校验修改内容",
  executing: "正在保存处理结果",
};

const quickReplies: Record<string, string[]> = {
  start: ["开始做", "稍后再说"],
  progress: ["做完了", "还剩一些", "还没开始"],
  due: ["已交付", "要延期"],
  follow_up: ["收到了", "还没到"],
  fixed: ["开始了", "推迟一点"],
  risk: ["帮我调整", "先这样"],
};

const replies = reactive<Record<string, string>>({});
const quick = (n: Notice) => quickReplies[n.kind] || [];
const answering = reactive(new Set<string>());
const visibleNotices = computed(() =>
  w.notices.filter((n) => !answering.has(n.id)),
);
const today = computed(() =>
  w.slots.filter(
    (s) => new Date(s.start).toDateString() === new Date().toDateString(),
  ),
);

function slotRingStatus(s: Slot) {
  if (s.held) return "paused";
  if (s.task_status) return s.task_status;
  return s.kind === "fixed" ? "todo" : "doing";
}

// The task drawer behaves like a dialog: focus moves in when it opens and back to the row when it closes.
function openInspect(event: Event, id: string) {
  drawerOrigin.value = event.currentTarget as HTMLElement | null;
  inspectTaskId.value = id;
  void nextTick(() => drawerClose.value?.focus());
}

function closeInspect() {
  inspectTaskId.value = "";
  void nextTick(() => drawerOrigin.value?.focus());
}

async function load() {
  const r = await api<{ items: Chat[] }>("/chat/messages");
  if (disposed) return;
  messages.value = r.items;
  await nextTick();
  log.value?.scrollTo(0, log.value.scrollHeight);
}

onMounted(async () => {
  try {
    await load();
    const m = await api<Model>("/settings/model");
    ready.value = m.configured;
    modelLabel.value = m.configured ? m.name || m.model : "";
    if (disposed) return;
    const running = messages.value.find(
      (msg) => msg.role === "assistant" && msg.status === "running" && msg.request_id,
    );
    loaded.value = true;
    if (running) await follow(running.request_id!);
  } catch (e) {
    err.value = errorText(e);
  }
});

async function scroll() {
  const nearBottom =
    !log.value ||
    log.value.scrollHeight - log.value.scrollTop - log.value.clientHeight < 120;
  await nextTick();
  if (nearBottom) log.value?.scrollTo(0, log.value.scrollHeight);
}

function assistant(rid: string) {
  return messages.value.find(
    (m) => m.role === "assistant" && m.request_id === rid,
  );
}

function receive(event: ChatEvent) {
  if (disposed) return;
  const m = assistant(event.request_id);
  if (!m || event.sequence <= (m.sequence || 0)) return;
  m.sequence = event.sequence;
  const data = event.data;
  if (event.type === "accepted") {
    const user = messages.value.find(
      (v) => v.role === "user" && v.request_id === event.request_id,
    );
    if (user) user.id = String(data.user_message_id);
    m.id = String(data.assistant_message_id);
    m.reasoning = "";
    m.text = "";
    m.error = null;
    m.status = "running";
    m.stage = "accepted";
  } else if (event.type === "reasoning_delta") {
    m.reasoning = (m.reasoning || "") + String(data.text || "");
  } else if (event.type === "status") {
    m.stage = String(data.stage);
  } else if (event.type === "result") {
    const result = data as unknown as ChatResult;
    m.text = result.text;
    m.status = "succeeded";
    m.stage = "succeeded";
    m.error = null;
  } else if (event.type === "error") {
    m.text = String(data.message);
    m.status = "failed";
    m.stage = "failed";
    m.error = data;
  } else if (event.type === "done") {
    m.status = data.status === "succeeded" ? "succeeded" : "failed";
  }
  connection.value = "";
  void scroll();
}

async function synchronize(rid: string) {
  const run = await api<ChatRun>(`/chat/runs/${encodeURIComponent(rid)}`);
  const m = assistant(rid);
  if (m) {
    Object.assign(m, {
      id: run.assistant_message_id,
      status: run.status,
      stage: run.stage,
      reasoning: run.reasoning,
      error: run.error,
      sequence: run.sequence,
    });
    if (run.result) m.text = run.result.text;
    else if (run.error) m.text = String(run.error.message);
  }
  const user = messages.value.find(
    (v) => v.role === "user" && v.request_id === rid,
  );
  if (user) user.id = run.user_message_id;
  return run;
}

async function follow(
  rid: string,
  text?: string,
  about?: About,
): Promise<"rejected" | undefined> {
  busy.value = true;
  started = Date.now();
  elapsed.value = 0;
  controller = new AbortController();
  const signal = controller.signal;
  try {
    if (text !== undefined) {
      const body: ChatRequest = { text, request_id: rid };
      if (about) body.about = about;
      await chatStream("/chat/messages/stream", body, receive, signal);
    } else {
      await chatStream(
        `/chat/runs/${encodeURIComponent(rid)}/events?after=${assistant(rid)?.sequence || 0}`,
        undefined,
        receive,
        signal,
      );
    }
  } catch (e) {
    if (signal.aborted || disposed) return;
    report({
      event: "chat.disconnected",
      level: "WARNING",
      trace_id: rid,
      code: "stream_interrupted",
      frames: errorFrames(e),
    });
    const rejected = e as { status?: number };
    const local = assistant(rid);
    if (
      rejected?.status &&
      rejected.status >= 400 &&
      rejected.status < 500 &&
      local?.id === "assistant-" + rid
    ) {
      local.status = "failed";
      local.stage = "failed";
      local.text = errorText(e);
      local.error = { code: "request_rejected", request_id: rid };
      return "rejected";
    }
    connection.value = "连接中断，正在核对处理结果…";
    try {
      const run = await synchronize(rid);
      report({ event: "chat.recovered", trace_id: rid, stage: run.status });
      if (run.status === "running") {
        await chatStream(
          `/chat/runs/${encodeURIComponent(rid)}/events?after=${run.sequence}`,
          undefined,
          receive,
          signal,
        );
      }
    } catch {
      if (signal.aborted || disposed) return;
      connection.value = "暂时无法核对本轮结果，请恢复连接后查看。";
      const m = assistant(rid);
      if (m) {
        m.stage = "disconnected";
        m.text = errorText(e);
      }
    }
  } finally {
    if (!disposed) {
      busy.value = false;
      if (assistant(rid)?.stage !== "disconnected") connection.value = "";
      try {
        await w.refresh();
      } catch {
        err.value = "任务面板暂未刷新，请稍后重试。";
      }
    }
  }
}

async function deliver(rid: string, text: string, about?: About) {
  const at = about ? w.notices.findIndex((n) => n.id === about.notice_id) : -1;
  const notice = at >= 0 ? w.notices[at] : undefined;
  if (notice) w.notices.splice(at, 1);
  if (about) answering.add(about.notice_id);
  const outcome = await follow(rid, text, about);
  if (about) answering.delete(about.notice_id);
  if (outcome === "rejected") {
    if (notice && !w.notices.some((n) => n.id === notice.id))
      w.notices.splice(Math.min(at, w.notices.length), 0, notice);
  } else if (about) {
    delete replies[about.notice_id];
    const back = w.notices.findIndex((n) => n.id === about.notice_id);
    if (back >= 0) w.notices.splice(back, 1);
  }
}

async function send(text = w.draft, about?: About) {
  if (!text.trim() || busy.value || !loaded.value) return;
  text = text.trim();
  const rid = crypto.randomUUID();
  report({ event: "chat.submitted", trace_id: rid });
  busy.value = true;
  if (about === undefined) w.draft = "";
  err.value = "";
  const created_at = new Date().toISOString();
  const user: ChatMessage = {
    id: "user-" + rid,
    role: "user",
    text,
    created_at,
    request_id: rid,
    reasoning: "",
    sequence: 0,
  };
  if (about) {
    user.about = about;
    user.quote = w.notices.find((n) => n.id === about.notice_id)?.text;
  }
  messages.value.push(user, {
    id: "assistant-" + rid,
    role: "assistant",
    text: "",
    created_at,
    request_id: rid,
    status: "running",
    stage: "accepted",
    reasoning: "",
    sequence: 0,
  });
  await nextTick();
  log.value?.scrollTo(0, log.value.scrollHeight);
  await deliver(rid, text, about);
}

function reply(n: Notice, text = replies[n.id]) {
  return send(text, { notice_id: n.id, task_id: n.task_id, kind: n.kind });
}

function enter(e: KeyboardEvent, n: Notice) {
  if (e.isComposing) return;
  e.preventDefault();
  reply(n);
}

async function retry(m: ChatMessage) {
  if (busy.value || !m.request_id) return;
  const user = messages.value.find(
    (v) => v.request_id === m.request_id && v.role === "user",
  );
  if (!user) {
    err.value = "请刷新后重试本轮消息。";
    return;
  }
  m.sequence = 0;
  m.status = "running";
  m.stage = "accepted";
  await deliver(m.request_id, user.text, user.about ?? undefined);
}

async function read(id: string) {
  try {
    await w.markRead(id);
    delete replies[id];
  } catch (e) {
    err.value = errorText(e);
  }
}
</script>

<template>
  <div class="split work">
    <section class="pane chat-pane">
      <header>
        <h1>工作台</h1>
        <span class="muted" style="font-size: var(--fs-xs)">
          / 自然录入 · 协商取舍 · 明确决定即落实
        </span>
      </header>

      <div ref="log" class="thread">
        <div v-if="!messages.length" class="empty">
          <h2>今天有什么工作？</h2>
          <p>自然告诉我一件要做的事、补充时间限制，或先手动记录下来。</p>
          <RouterLink class="primary" to="/tasks?new=1">记录任务</RouterLink>
        </div>

        <article
          v-for="m in messages"
          :key="m.id"
          :class="['message', m.role]"
        >
          <p v-if="m.quote" class="quote">回复提醒：{{ m.quote }}</p>
          <details
            v-if="m.role === 'assistant' && m.reasoning"
            class="thinking"
            :open="m.status === 'running'"
          >
            <summary>{{ m.status === "running" ? "正在思考" : "思考过程" }}</summary>
            <div class="thinking-content">{{ m.reasoning }}</div>
          </details>
          <div
            v-if="m.text"
            :class="{ 'message-failure': m.status === 'failed' }"
          >
            {{ m.text }}
          </div>
          <div
            v-if="m.role === 'assistant' && m.status === 'running'"
            class="chat-status"
            role="status"
          >
            <span v-if="busy" class="activity-dot" aria-hidden="true"></span>
            {{ connection || stages[m.stage || "accepted"] || "正在核对处理状态" }}
            <span v-if="busy" class="elapsed">{{ elapsed }} 秒</span>
          </div>
          <div
            v-if="
              m.role === 'assistant' &&
              (m.status === 'failed' || m.stage === 'disconnected')
            "
            class="message-actions"
          >
            <button :disabled="busy" @click="retry(m)">
              {{ m.stage === "disconnected" ? "恢复并核对" : "重试" }}
            </button>
            <RouterLink
              :to="{
                path: '/settings',
                query: { tab: 'logs', trace_id: m.request_id },
              }"
            >
              查看日志
            </RouterLink>
            <small v-if="m.error">
              错误类型：{{ m.error.code }} · 对话编号：{{ m.request_id }}
            </small>
          </div>
        </article>
      </div>

      <p v-if="ready === false" class="hint" style="max-width: 780px; width: 100%; margin-inline: auto">
        尚未配置模型，手动记录不受影响。
        <RouterLink to="/settings?tab=model">配置模型</RouterLink>
      </p>
      <p v-if="err" class="error" role="alert" style="max-width: 780px; width: 100%; margin-inline: auto; margin-bottom: 8px">
        {{ err }}
      </p>

      <form class="composer" @submit.prevent="send()">
        <div v-if="ready || today.length" class="composer-context" aria-hidden="true">
          <span class="ctx-pill">@今日安排</span>
          <span v-if="modelLabel" class="ctx-pill neutral">
            <Sparkles :size="11" /> {{ modelLabel }}
          </span>
        </div>
        <textarea
          v-autosize
          v-model="w.draft"
          aria-label="给有序的消息"
          placeholder="补充限制，或告诉我你的决定…"
          rows="1"
          @keydown.enter.exact="
            (e) => {
              if (!e.isComposing) {
                e.preventDefault();
                send();
              }
            }
          "
        />
        <button
          aria-label="发送"
          :disabled="busy || !loaded || !w.draft.trim()"
        >
          <SendHorizontal :size="14" />
        </button>
      </form>
    </section>

    <PaneDivider
      panel="work"
      label="今日安排宽度"
      side="right"
      :min="220"
      :max="540"
      :reserve="328"
      :fraction="0.32"
    />

    <aside :class="['aside', 'today', { expanded }]">
      <h2>今日安排</h2>
      <button
        class="mobile-toggle"
        @click="expanded = !expanded"
        :aria-expanded="expanded"
      >
        今日安排 <ChevronDown :size="15" />
      </button>

      <div class="today-body">
        <template v-if="visibleNotices.length">
          <h3 style="margin-top: 2px; display: flex; align-items: center; gap: 6px">
            待回复提醒
            <span class="tag">{{ visibleNotices.length }}</span>
          </h3>
          <div v-for="n in visibleNotices" :key="n.id" class="notice">
            <p>{{ n.text }}</p>
            <button class="notice-read" @click="read(n.id)">标记已读</button>
            <div
              v-if="quick(n).length"
              class="quick-replies"
              role="group"
              aria-label="快捷回复"
            >
              <button
                v-for="q in quick(n)"
                :key="q"
                class="chip"
                :disabled="busy || !loaded"
                @click="reply(n, q)"
              >
                {{ q }}
              </button>
            </div>
            <form class="notice-reply" @submit.prevent="reply(n)">
              <input
                v-model="replies[n.id]"
                :aria-label="`回复提醒：${n.text}`"
                placeholder="回复提醒…"
                autocomplete="off"
                :disabled="busy || !loaded"
                @keydown.enter.exact="enter($event, n)"
              />
              <button
                type="submit"
                aria-label="发送回复"
                :disabled="busy || !loaded || !replies[n.id]?.trim()"
              >
                <SendHorizontal :size="14" />
              </button>
            </form>
          </div>
        </template>

        <div class="today-header-meta">
          <span style="font-size: var(--fs-small); font-weight: 600">
            {{ dayLabel(new Date()) }}
          </span>
          <small style="color: var(--ring-done); font-weight: 560">当前生效</small>
        </div>

        <p v-if="!today.length" class="subtle" style="padding: 8px 0">
          今天还没有已安排的事项。
        </p>

        <button
          v-for="s in today"
          :key="s.id"
          type="button"
          class="slot-row"
          :class="{ held: s.held }"
          :data-kind="s.kind"
          @click="openInspect($event, s.task_id)"
        >
          <StatusRing :status="slotRingStatus(s)" />
          <span>
            {{ time(s.start) }}<template v-if="s.end">–{{ time(s.end) }}</template>
          </span>
          <b>{{ s.title }}</b>
          <span v-if="s.held" class="tag">挂起</span>
          <LockKeyhole
            v-if="s.kind === 'fixed'"
            aria-label="固定"
            :size="12"
            style="color: var(--accent)"
          />
          <small v-if="!s.end">{{ s.kind === "due" ? "交付" : "跟进" }}</small>
        </button>
      </div>
    </aside>

    <!-- Slide-over Task Inspector Drawer -->
    <div
      v-if="inspectTaskId"
      class="drawer-backdrop"
      @click.self="closeInspect()"
      @keydown.esc.stop="closeInspect()"
    >
      <div class="drawer-sheet" role="dialog" aria-modal="true" aria-label="任务详情">
        <div style="display: flex; justify-content: flex-end; margin-bottom: 6px">
          <button ref="drawerClose" type="button" class="outline" @click="closeInspect()">
            关闭
          </button>
        </div>
        <TaskDetail
          :id="inspectTaskId"
          :key="inspectTaskId"
          @close="closeInspect"
        />
      </div>
    </div>
  </div>
</template>
