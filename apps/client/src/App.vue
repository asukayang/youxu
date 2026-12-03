<script setup lang="ts">
import { nextTick, onMounted, onBeforeUnmount, ref, watch } from "vue";
import PaneDivider from "./components/PaneDivider.vue";
import Diagnostics from "./components/Diagnostics.vue";
import TaskEditor from "./components/TaskEditor.vue";
import {
  Sparkles,
  SquareCheck,
  CalendarDays,
  PanelLeftClose,
  PanelLeftOpen,
  Settings,
  Plus,
  Sun,
  Moon,
} from "lucide-vue-next";
import { useRoute, useRouter } from "vue-router";
import { api, ApiError, errorText, setCsrf, shell } from "./api";
import { useWorkspace } from "./store";
import type { Model, Session, Task } from "./types";

const w = useWorkspace(),
  route = useRoute(),
  router = useRouter(),
  user = ref(""),
  owner = ref(""),
  name = ref(""),
  password = ref(""),
  busy = ref(true),
  error = ref(""),
  modelStatus = ref<{ configured: boolean; name: string }>({
    configured: false,
    name: "",
  }),
  quickCapture = ref(false),
  dark = ref(false);

const navHidden = ref(false),
  hideButton = ref<HTMLButtonElement>(),
  showButton = ref<HTMLButtonElement>();
const showLocalLogs = ref(false),
  desktop = !!shell();

try {
  navHidden.value = localStorage.getItem("youxu.layout.nav.hidden") === "true";
  dark.value = localStorage.getItem("youxu.theme") === "dark";
} catch {
  /* storage optional */
}

function applyTheme() {
  document.documentElement.dataset.theme = dark.value ? "dark" : "light";
}
applyTheme();

function toggleTheme() {
  dark.value = !dark.value;
  applyTheme();
  try {
    localStorage.setItem("youxu.theme", dark.value ? "dark" : "light");
  } catch {
    /* storage optional */
  }
}

async function toggleNavigation() {
  navHidden.value = !navHidden.value;
  try {
    localStorage.setItem("youxu.layout.nav.hidden", String(navHidden.value));
  } catch {
    /* storage optional */
  }
  await nextTick();
  (navHidden.value ? showButton.value : hideButton.value)?.focus();
}

const mainLinks = [
  ["/", "工作台", Sparkles],
  ["/tasks", "任务", SquareCheck],
  ["/calendar", "日程", CalendarDays],
] as const;

function expired() {
  setCsrf("");
  user.value = "";
}

async function refreshModelBadge() {
  if (!user.value) return;
  try {
    const m = await api<Model>("/settings/model");
    modelStatus.value = { configured: m.configured, name: m.name || m.model };
  } catch {
    /* non-blocking badge */
  }
}

async function refresh() {
  if (!user.value) return;
  try {
    await Promise.all([w.refresh(), w.poll(), refreshModelBadge()]);
    error.value = "";
  } catch (e) {
    error.value = errorText(e);
  }
}

function session(s: Session) {
  if (owner.value !== s.username) {
    w.reset();
    owner.value = s.username;
  }
  user.value = s.username;
  setCsrf(s.csrf_token || "");
  password.value = "";
  void refresh();
}

async function login() {
  busy.value = true;
  error.value = "";
  try {
    session(
      await api<Session>("/session", "POST", {
        username: name.value.trim(),
        password: password.value,
      }),
    );
  } catch (e) {
    error.value = errorText(e);
  } finally {
    busy.value = false;
  }
}

async function logout() {
  try {
    await api("/session", "DELETE");
    expired();
    owner.value = "";
    w.reset();
  } catch (e) {
    error.value = errorText(e);
  }
}

async function onQuickSaved(t: Task) {
  quickCapture.value = false;
  try {
    await w.refresh();
    if (route.path === "/tasks") {
      await router.replace({ path: "/tasks", query: { id: t.id } });
    }
  } catch (e) {
    error.value = errorText(e);
  }
}

function onGlobalKeydown(e: KeyboardEvent) {
  if (!user.value) return;
  if (e.key === "Escape" && quickCapture.value) {
    quickCapture.value = false;
    return;
  }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    quickCapture.value = !quickCapture.value;
  }
}

let timer: ReturnType<typeof setInterval>;
onMounted(async () => {
  window.addEventListener("youxu:expired", expired);
  window.addEventListener("focus", refresh);
  window.addEventListener("online", refresh);
  window.addEventListener("keydown", onGlobalKeydown);
  timer = setInterval(() => {
    if (user.value && (!document.hidden || shell()))
      w.poll().catch((e) => (error.value = errorText(e)));
  }, 60000);
  try {
    session(await api<Session>("/session"));
  } catch (e) {
    if (!(e instanceof ApiError && e.status === 401))
      error.value = errorText(e);
  } finally {
    busy.value = false;
  }
});

onBeforeUnmount(() => {
  window.removeEventListener("focus", refresh);
  window.removeEventListener("online", refresh);
  window.removeEventListener("youxu:expired", expired);
  window.removeEventListener("keydown", onGlobalKeydown);
  clearInterval(timer);
});

watch(
  () => route.path,
  () => {
    if (user.value) {
      if (route.path === "/") w.date = new Date();
      void refresh();
    }
  },
);
</script>

<template>
  <UApp>
    <!-- Sheet 06A: Warm Mica Sign-In Screen -->
    <main v-if="!user && !showLocalLogs" class="signin">
      <form @submit.prevent="login">
        <div class="signin-header">
          <span class="signin-orb" aria-hidden="true">序</span>
          <h1>登录工作区</h1>
          <p class="muted" style="font-size: var(--fs-small)">
            用同一账号，在网页与 Windows 桌面继续安排工作。
          </p>
        </div>
        <label>
          账号
          <input v-model="name" autocomplete="username" placeholder="请输入账号" required />
        </label>
        <label>
          密码
          <input
            v-model="password"
            type="password"
            autocomplete="current-password"
            placeholder="请输入密码"
            required
          />
        </label>
        <p v-if="error" class="error" role="alert">{{ error }}</p>
        <button class="primary" :disabled="busy">
          {{ busy ? "正在连接…" : "登录" }}
        </button>
        <button
          v-if="desktop"
          type="button"
          class="outline"
          @click="showLocalLogs = true"
        >
          查看本机连接日志
        </button>
      </form>
    </main>

    <!-- Desktop Offline Connection Diagnostics -->
    <section v-if="!user && showLocalLogs" class="local-diagnostics">
      <button class="outline" @click="showLocalLogs = false">返回登录</button>
      <Diagnostics local-only />
    </section>

    <!-- Main Hybrid Shell (Warm Mica Outer + Linear Inset White Stage) -->
    <div
      v-if="owner"
      v-show="user"
      class="workspace"
      :class="{ 'nav-hidden': navHidden }"
    >
      <nav id="main-navigation" aria-label="主导航">
        <div class="nav-heading">
          <div class="brand-group">
            <span class="brand-orb" aria-hidden="true">序</span>
            <strong class="brand">有序</strong>
          </div>
          <button
            ref="hideButton"
            type="button"
            class="nav-toggle"
            aria-controls="main-navigation"
            aria-expanded="true"
            aria-label="隐藏主导航"
            title="隐藏主导航"
            @click="toggleNavigation"
          >
            <PanelLeftClose :size="15" />
          </button>
        </div>

        <button
          type="button"
          class="nav-quick-btn"
          title="快速记录任务 (Ctrl+K)"
          @click="quickCapture = true"
        >
          <span class="nav-quick-left">
            <Plus :size="14" aria-hidden="true" />
            <span class="nav-quick-label">快速记事</span>
          </span>
          <kbd class="kbd-hint" aria-hidden="true">Ctrl K</kbd>
        </button>

        <RouterLink
          v-for="[to, label, icon] in mainLinks"
          :key="to"
          :to="to"
          :aria-label="label"
          :title="label"
          class="navlink"
        >
          <component :is="icon" :size="16" aria-hidden="true" />
          <span class="nav-label">{{ label }}</span>
        </RouterLink>

        <div class="nav-spacer" aria-hidden="true" />

        <div class="nav-footer-tools">
          <button
            type="button"
            class="model-capsule"
            :title="modelStatus.configured ? `当前模型：${modelStatus.name}` : '前往配置外部大模型'"
            @click="router.push('/settings?tab=model')"
          >
            <span
              class="status-dot"
              :class="modelStatus.configured ? 'ready' : 'unready'"
              aria-hidden="true"
            />
            <span style="overflow: hidden; text-overflow: ellipsis; flex: 1">
              {{ modelStatus.configured ? modelStatus.name || "模型已就绪" : "模型未配置" }}
            </span>
          </button>

          <div class="nav-bottom-row">
            <RouterLink
              to="/settings"
              aria-label="设置"
              title="设置"
              class="navlink"
            >
              <Settings :size="16" aria-hidden="true" />
              <span class="nav-label">设置</span>
            </RouterLink>
            <button
              type="button"
              class="theme-btn"
              :aria-label="dark ? '切换到日间浅色模式' : '切换到夜间深色模式'"
              :title="dark ? '切换到日间浅色模式' : '切换到夜间深色模式'"
              @click="toggleTheme"
            >
              <Sun v-if="dark" :size="14" />
              <Moon v-else :size="14" />
            </button>
          </div>
        </div>
      </nav>

      <PaneDivider
        panel="nav"
        label="主导航宽度"
        side="left"
        :min="64"
        :max="320"
        :reserve="540"
        :fraction="0.14"
      />

      <main class="stage">
        <button
          v-if="navHidden"
          ref="showButton"
          type="button"
          class="nav-toggle nav-restore"
          aria-controls="main-navigation"
          aria-expanded="false"
          aria-label="显示主导航"
          title="显示主导航"
          @click="toggleNavigation"
        >
          <PanelLeftOpen :size="15" /> 主导航
        </button>

        <p v-if="error" role="alert" class="banner">
          <span>{{ error }}</span>
          <button type="button" class="outline" @click="refresh">重试</button>
        </p>

        <RouterView v-slot="{ Component }">
          <KeepAlive :key="owner" :max="1">
            <component
              v-if="user"
              :is="Component"
              :key="route.path"
              @logout="logout"
            />
          </KeepAlive>
        </RouterView>
      </main>
    </div>

    <!-- Sheet 04A: Linear Borderless Quick-Create Modal -->
    <div
      v-if="user && quickCapture"
      class="modal-backdrop"
      @click.self="quickCapture = false"
    >
      <div class="modal-dialog" role="dialog" aria-modal="true" aria-label="记录任务">
        <TaskEditor
          modal
          @saved="onQuickSaved"
          @cancel="quickCapture = false"
        />
      </div>
    </div>
  </UApp>
</template>

<style scoped>
.local-diagnostics {
  padding: 20px 24px;
  max-width: 1080px;
  margin: 0 auto;
  height: 100vh;
  overflow: auto;
}
.local-diagnostics > button {
  margin-bottom: 16px;
}
</style>
