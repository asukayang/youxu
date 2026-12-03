import { createApp } from "vue";
import {
  createRouter,
  createWebHistory,
  createWebHashHistory,
} from "vue-router";
import { createPinia } from "pinia";
import ui from "@nuxt/ui/vue-plugin";
import { shell } from "./api";
import App from "./App.vue";
import "./style.css";
import { api } from "./api";
import { configureDiagnostics, report, errorFrames } from "./diagnostics";
configureDiagnostics((entry) => api("/diagnostics/client", "POST", entry));
window.addEventListener("error", (event) => report({ event: "client.error", level: "ERROR", code: "window_error", frames: errorFrames(event.error) }));
window.addEventListener("unhandledrejection", (event) => report({ event: "client.error", level: "ERROR", code: "unhandled_rejection", frames: errorFrames(event.reason) }));
const routes = [
  { path: "/", name: "work", component: () => import("./pages/Work.vue") },
  {
    path: "/tasks",
    name: "tasks",
    component: () => import("./pages/Tasks.vue"),
  },
  {
    path: "/calendar",
    name: "calendar",
    component: () => import("./pages/Calendar.vue"),
  },
  {
    path: "/settings",
    name: "settings",
    component: () => import("./pages/Settings.vue"),
  },
  { path: "/:pathMatch(.*)*", redirect: "/" },
];
const app = createApp(App);
app.config.errorHandler = (error) => {
  report({ event: "client.error", level: "ERROR", code: "vue_error", frames: errorFrames(error) });
  console.error(error);
};
app
  .use(createPinia())
  .use(
    createRouter({
      history: shell() ? createWebHashHistory() : createWebHistory(),
      routes,
    }),
  )
  .use(ui)
  .mount("#app");
