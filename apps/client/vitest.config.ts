import { defineConfig } from "vitest/config";
import vue from "@vitejs/plugin-vue";
export default defineConfig({ plugins: [vue()], test: {
  include: ["tests/*.test.ts"], testTransformMode: { web: ["**/work-chat.test.ts", "**/task-detail.test.ts", "**/pane-divider.test.ts"] },
} });
