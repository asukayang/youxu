<script setup lang="ts">
import type { Status } from "../types";

defineProps<{ status: Status | string }>();
</script>

<template>
  <svg
    class="status-ring"
    width="14"
    height="14"
    viewBox="0 0 14 14"
    fill="none"
    aria-hidden="true"
  >
    <!-- 进行中: Indigo ring + 3/4 pie sector -->
    <template v-if="status === 'doing'">
      <circle cx="7" cy="7" r="5.8" stroke="var(--ring-doing)" stroke-width="1.5" />
      <path d="M 7 2.6 A 4.4 4.4 0 1 1 2.6 7 L 7 7 Z" fill="var(--ring-doing)" />
    </template>

    <!-- 等待反馈: Dashed violet ring + center dot -->
    <template v-else-if="status === 'waiting'">
      <circle
        cx="7"
        cy="7"
        r="5.8"
        stroke="var(--ring-waiting)"
        stroke-width="1.5"
        stroke-dasharray="3 2"
      />
      <circle cx="7" cy="7" r="2.1" fill="var(--ring-waiting)" />
    </template>

    <!-- 已暂停: Amber ring + pause bars -->
    <template v-else-if="status === 'paused'">
      <circle cx="7" cy="7" r="5.8" stroke="var(--ring-paused)" stroke-width="1.5" />
      <line x1="5.4" y1="4.6" x2="5.4" y2="9.4" stroke="var(--ring-paused)" stroke-width="1.4" stroke-linecap="round" />
      <line x1="8.6" y1="4.6" x2="8.6" y2="9.4" stroke="var(--ring-paused)" stroke-width="1.4" stroke-linecap="round" />
    </template>

    <!-- 已完成: Solid emerald circle + checkmark -->
    <template v-else-if="status === 'done'">
      <circle cx="7" cy="7" r="6.3" fill="var(--ring-done)" />
      <polyline
        points="4.2,7.2 6.1,9.1 9.9,5.0"
        stroke="#ffffff"
        stroke-width="1.5"
        stroke-linecap="round"
        stroke-linejoin="round"
      />
    </template>

    <!-- 待开始: Dashed neutral slate circle -->
    <template v-else>
      <circle
        cx="7"
        cy="7"
        r="5.8"
        stroke="var(--ring-todo)"
        stroke-width="1.5"
        stroke-dasharray="3.1 2.1"
      />
    </template>
  </svg>
</template>

<style scoped>
.status-ring {
  flex-shrink: 0;
  display: inline-block;
  vertical-align: -2px;
}
</style>
