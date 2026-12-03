<script setup lang="ts">
import PaneDivider from "../components/PaneDivider.vue";
import Diagnostics from "../components/Diagnostics.vue";
import { onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { CheckCircle2, XCircle, HelpCircle } from "lucide-vue-next";
import { api, errorText } from "../api";
import { useModelCatalog } from "../modelCatalog";
import type { Pref, Model, Probe } from "../types";

const route = useRoute(),
  tab = ref(
    route.query.tab === "model"
      ? "model"
      : route.query.tab === "logs"
        ? "logs"
        : "work",
  ),
  pref = ref<Pref>(),
  model = ref<Model>(),
  secret = ref(""),
  msg = ref(""),
  probeResult = ref<Probe | null>(null),
  err = ref(""),
  busy = ref(false);

const {
  models,
  loading: listing,
  notice: catalogNotice,
  fetchModels,
} = useModelCatalog(() => model.value?.base_url ?? "", secret);
const manualModel = ref(false);

defineEmits<{ logout: [] }>();

watch(tab, () => {
  msg.value = "";
  err.value = "";
  probeResult.value = null;
});

watch(
  () => route.query.tab,
  (value) => {
    tab.value = value === "logs" ? "logs" : value === "model" ? "model" : "work";
  },
);

async function load() {
  err.value = "";
  await Promise.all([
    api<Pref>("/settings/preferences")
      .then((v) => (pref.value = v))
      .catch((e) => (err.value = errorText(e))),
    api<Model>("/settings/model")
      .then((v) => (model.value = v.configured ? v : { ...v, model: "" }))
      .catch((e) => (err.value = errorText(e))),
  ]);
}
onMounted(load);

async function save(action: "pref" | "test" | "model") {
  busy.value = true;
  err.value = msg.value = "";
  if (action !== "test") probeResult.value = null;
  try {
    if (action === "pref") {
      await api("/settings/preferences", "PUT", pref.value);
      msg.value = "已保存偏好，仅用于后续安排。";
    } else {
      const m = model.value!;
      const body = {
        name: m.name || m.model,
        protocol: "openai-compatible",
        base_url: m.base_url,
        model: m.model,
        ...(secret.value ? { api_key: secret.value } : {}),
      };
      if (action === "test") {
        const r = await api<Probe>("/settings/model/test", "POST", body);
        probeResult.value = r;
        msg.value = `认证${r.authentication == null ? "未确认" : r.authentication ? "通过" : "未通过"}，模型${r.availability == null ? "未确认" : r.availability ? "可用" : "不可用"}，结构化调用${r.structured ? "通过" : "未通过"}。${r.message || ""}未切换当前配置。`;
      } else {
        await api("/settings/model", "PUT", body);
        secret.value = "";
        model.value = await api<Model>("/settings/model");
        probeResult.value = null;
        msg.value = "已保存并选用当前模型。";
      }
    }
  } catch (e) {
    err.value = errorText(e);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <div class="settings">
    <aside class="settings-nav">
      <h1>设置</h1>
      <button :class="{ active: tab === 'work' }" @click="tab = 'work'">
        工作与提醒
      </button>
      <button :class="{ active: tab === 'model' }" @click="tab = 'model'">
        模型连接
      </button>
      <button :class="{ active: tab === 'logs' }" @click="tab = 'logs'">
        调试与日志
      </button>
      <button class="logout" @click="$emit('logout')">退出登录</button>
    </aside>

    <PaneDivider
      panel="settings"
      label="设置导航宽度"
      side="left"
      :min="135"
      :max="300"
      :reserve="380"
      :fraction="0.18"
    />

    <section class="settings-body">
      <Diagnostics v-if="tab === 'logs'" />

      <!-- Sheet 05A: Fluent-Grouped Linear Work & Reminder Preferences -->
      <div v-else-if="tab === 'work'" class="settings-section">
        <h2>工作与提醒</h2>
        <p class="muted" style="font-size: var(--fs-small); margin-top: 2px">
          只用于后续排程计算，不会擅自改动已确认的生效日程。
        </p>

        <form v-if="pref" class="preferences" @submit.prevent="save('pref')">
          <div class="grouped-card">
            <fieldset>
              <legend>常规工作日</legend>
              <div class="days">
                <label
                  v-for="(d, i) in ['一', '二', '三', '四', '五', '六', '日']"
                  :key="d"
                  class="day-pill"
                  :class="{ checked: pref.weekdays.includes(i) }"
                >
                  <input
                    v-model="pref.weekdays"
                    type="checkbox"
                    :value="i"
                  />周{{ d }}
                </label>
              </div>
            </fieldset>

            <div v-for="(pair, i) in pref.windows" :key="i" class="setting-row">
              <span style="font-size: var(--fs-small); font-weight: 540; color: var(--ink-secondary)">
                {{ i === 0 ? "上午时段" : i === 1 ? "下午时段" : "时段 " + (i + 1) }}
              </span>
              <div class="times">
                <input
                  v-model="pair[0]"
                  type="time"
                  class="mono-input"
                  required
                  aria-label="开始时间"
                />
                <span class="muted">→</span>
                <input
                  v-model="pair[1]"
                  type="time"
                  class="mono-input"
                  required
                  aria-label="结束时间"
                />
              </div>
            </div>

            <label class="setting-row">
              <span>所在时区</span>
              <input v-model="pref.timezone" class="mono-input" required />
            </label>

            <label class="setting-row">
              <span>提醒偏好</span>
              <select v-model="pref.repeat_minutes">
                <option :value="null">不重复询问</option>
                <option
                  v-for="n in [
                    ...new Set([
                      15,
                      30,
                      60,
                      ...(pref.repeat_minutes ? [pref.repeat_minutes] : []),
                    ]),
                  ]"
                  :key="n"
                  :value="n"
                >
                  未回复时 {{ n }} 分钟后再问
                </option>
              </select>
            </label>

            <label v-if="pref.repeat_minutes" class="setting-row">
              <span>最多再问</span>
              <input
                v-model.number="pref.repeat_limit"
                type="number"
                class="mono-input"
                min="1"
                max="10"
                required
              />
            </label>
          </div>

          <div class="actions" style="justify-content: flex-end">
            <button
              class="primary"
              :disabled="busy || !pref.weekdays.length"
            >
              保存偏好
            </button>
          </div>
        </form>
      </div>

      <!-- Sheet 04B: External AI Model Connection -->
      <div v-else class="settings-section">
        <div style="display: flex; align-items: center; justify-content: space-between; gap: 10px">
          <div>
            <h2>模型连接</h2>
            <p class="muted" style="font-size: var(--fs-small); margin-top: 2px">
              接入外部 OpenAI 兼容服务；切换模型不会清空已有任务与排程限制。
            </p>
          </div>
          <span
            class="status-pill"
            :data-status="model?.configured ? 'done' : 'todo'"
          >
            {{ model?.configured ? "● 已选用" : "未配置" }}
          </span>
        </div>

        <form v-if="model" @submit.prevent="save('model')">
          <div class="grouped-card">
            <label class="setting-row">
              <span>配置名称</span>
              <input
                v-model="model.name"
                placeholder="请输入配置名称（如 DeepSeek）"
                required
              />
            </label>

            <label class="setting-row">
              <span>接口协议</span>
              <select>
                <option>OpenAI 兼容接口</option>
              </select>
            </label>

            <label class="setting-row">
              <span>服务地址</span>
              <input
                v-model="model.base_url"
                type="url"
                class="mono-input"
                required
                placeholder="https://…/v1"
              />
            </label>

            <label class="setting-row">
              <span>认证凭据</span>
              <input
                v-model="secret"
                autocomplete="new-password"
                type="password"
                :required="!model.configured"
                :placeholder="
                  model.configured
                    ? '原地址可留空，更换地址请重新输入'
                    : '请输入认证凭据'
                "
              />
            </label>

            <div class="setting-row catalog-row">
              <label for="model-id">模型标识</label>
              <div class="catalog-controls">
                <input
                  v-if="manualModel"
                  id="model-id"
                  v-model.trim="model.model"
                  class="mono-input"
                  required
                  placeholder="输入模型 ID"
                />
                <select v-else id="model-id" v-model="model.model" class="mono-input" required>
                  <option disabled value="">
                    {{ models.length ? "请选择模型" : "请选择或手动输入" }}
                  </option>
                  <option
                    v-if="model.model && !models.includes(model.model)"
                    :value="model.model"
                  >
                    {{ model.model }}
                  </option>
                  <option v-for="id in models" :key="id" :value="id">
                    {{ id }}
                  </option>
                </select>
                <div class="catalog-tools">
                  <button
                    type="button"
                    class="outline"
                    :disabled="busy || listing || !model.base_url"
                    @click="fetchModels"
                  >
                    {{
                      listing
                        ? "正在获取…"
                        : models.length
                          ? "刷新列表"
                          : "获取模型列表"
                    }}
                  </button>
                  <button
                    type="button"
                    class="outline"
                    @click="manualModel = !manualModel"
                  >
                    {{ manualModel ? "从列表选择" : "手动输入" }}
                  </button>
                </div>
              </div>
              <small v-if="catalogNotice" class="catalog-notice" role="status">
                {{ catalogNotice }}
              </small>
            </div>
          </div>

          <!-- Mint-Emerald Telemetry Probe Bar -->
          <div v-if="probeResult" class="probe-banner" role="status">
            <span class="probe-item" :data-ok="probeResult.authentication">
              <CheckCircle2 v-if="probeResult.authentication === true" :size="13" />
              <XCircle v-else-if="probeResult.authentication === false" :size="13" />
              <HelpCircle v-else :size="13" />
              认证{{ probeResult.authentication == null ? "未确认" : probeResult.authentication ? "通过" : "未通过" }}
            </span>
            <span class="probe-item" :data-ok="probeResult.availability">
              <CheckCircle2 v-if="probeResult.availability === true" :size="13" />
              <XCircle v-else-if="probeResult.availability === false" :size="13" />
              <HelpCircle v-else :size="13" />
              模型{{ probeResult.availability == null ? "未确认" : probeResult.availability ? "可用" : "不可用" }}
            </span>
            <span class="probe-item" :data-ok="probeResult.structured">
              <CheckCircle2 v-if="probeResult.structured" :size="13" />
              <XCircle v-else :size="13" />
              结构化调用{{ probeResult.structured ? "通过" : "未通过" }}
            </span>
          </div>

          <p class="hint">
            获取列表不会启用模型。必要的任务上下文将发送至所选服务；测试与保存会验证连接，可能产生服务商费用。
          </p>

          <div class="actions" style="justify-content: flex-end">
            <button
              type="button"
              class="outline"
              :disabled="busy || !model.base_url || !model.model"
              @click="save('test')"
            >
              测试连接
            </button>
            <button class="primary" :disabled="busy">保存并选用</button>
          </div>
        </form>
      </div>

      <p v-if="busy" class="status-feedback" role="status">正在处理…</p>
      <p v-if="msg" class="status-feedback ok" role="status">{{ msg }}</p>
      <p v-if="err" role="alert" class="error" style="max-width: 660px; margin-top: 10px">
        <span>{{ err }}</span>
        <button v-if="!model || !pref" class="outline" @click="load">重试</button>
      </p>
    </section>
  </div>
</template>

<style scoped>
.mono-input {
  font-family: var(--font-mono);
  font-size: 12px;
}
.catalog-controls {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
  min-width: 0;
}
.catalog-controls :is(input, select) {
  flex: 1 1 11rem;
  width: 0;
  max-width: 100%;
}
.catalog-tools {
  display: flex;
  gap: 5px;
  align-items: center;
}
.catalog-tools button {
  min-height: var(--ctrl-height);
  padding: 4px 9px;
  font-size: var(--fs-xs);
  white-space: nowrap;
}
.catalog-notice {
  grid-column: 2;
  overflow-wrap: anywhere;
}
.probe-banner {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  margin-top: 12px;
  padding: 8px 12px;
  border-radius: 8px;
  background: var(--done-bg);
  border: 1px solid rgba(16, 185, 129, 0.25);
  font-size: var(--fs-xs);
  font-weight: 580;
}
.probe-item {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--muted);
}
.probe-item[data-ok="true"] {
  color: var(--done-ink);
}
.probe-item[data-ok="false"] {
  color: var(--danger-ink);
}
.status-feedback {
  max-width: 660px;
  margin-top: 8px;
  padding: 7px 11px;
  border-radius: 6px;
  background: var(--surface-subtle);
  border: 1px solid var(--line);
  font-size: var(--fs-small);
  color: var(--muted);
}
.status-feedback.ok {
  background: var(--done-bg);
  color: var(--done-ink);
  border-color: rgba(16, 185, 129, 0.25);
}
@media (max-width: 720px) {
  .catalog-notice {
    grid-column: 1;
  }
}
</style>
