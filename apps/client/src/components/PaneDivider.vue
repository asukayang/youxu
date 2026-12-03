<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, shallowRef, watchEffect } from 'vue';

// The divider lives directly between two grid tracks. Only the explicitly
// adjusted width is saved; temporary viewport constraints never overwrite it.
const props = defineProps<{
  panel: string; label: string; side: 'left' | 'right';
  min: number; max: number; reserve: number; fraction: number;
}>();
const key = `youxu.layout.${props.panel}.width`;
const track = shallowRef<HTMLElement>(), available = shallowRef(0), preferred = shallowRef<number>();
const maximum = computed(() => Math.max(props.min, Math.min(props.max, available.value - props.reserve)));
const clamp = (n: number) => Math.round(Math.max(props.min, Math.min(maximum.value, n)));
const size = computed(() => clamp(preferred.value ?? available.value * props.fraction));
let observer: ResizeObserver;
onMounted(() => {
  const grid = track.value!.parentElement!;
  try {
    const saved = Number(localStorage.getItem(key));
    if (Number.isFinite(saved) && saved >= props.min && saved <= props.max) preferred.value = saved;
  } catch { /* Storage may be disabled. */ }
  available.value = grid.clientWidth;
  observer = new ResizeObserver(([entry]) => { available.value = Math.floor(entry.contentRect.width); });
  observer.observe(grid);
  watchEffect(() => grid.style.setProperty(props.panel === 'nav' ? '--nav-width' : '--panel-width', `${size.value}px`));
});
onBeforeUnmount(() => observer?.disconnect());
const direction = props.side === 'left' ? 1 : -1;
let drag: { id:number; x:number; size:number } | undefined;
function remember() { try { localStorage.setItem(key,String(size.value)); } catch { /* optional preference */ } }
function begin(e:PointerEvent) {
  if (e.button !== 0 || !e.isPrimary) return;
  const el = e.currentTarget as HTMLElement;
  el.focus({preventScroll:true}); el.setPointerCapture(e.pointerId);
  // Chromium keeps :focus-visible on a handle that was focused from a pointerdown whose default was
  // prevented, so the highlight would stay on after the drag. Remember that this focus came from the
  // pointer; the stylesheet skips the focus highlight while the mark is present.
  el.dataset.pointer = '';
  drag = {id:e.pointerId,x:e.clientX,size:size.value};
}
function move(e:PointerEvent) {
  if (drag?.id === e.pointerId) preferred.value = clamp(drag.size + direction*(e.clientX-drag.x));
}
function finish(e:PointerEvent) {
  if (drag?.id !== e.pointerId) return;
  drag = undefined; remember();
}
function keydown(e:KeyboardEvent) {
  const delta = (e.shiftKey ? 48 : 16) * direction;
  const next = {ArrowLeft:size.value-delta,ArrowRight:size.value+delta,Home:props.min,End:maximum.value}[e.key as 'ArrowLeft'|'ArrowRight'|'Home'|'End'];
  if (typeof next !== 'number') return;
  e.preventDefault();
  // Adjusting with the keyboard is keyboard use: show the focus highlight from now on.
  delete (e.currentTarget as HTMLElement).dataset.pointer;
  preferred.value = clamp(next); remember();
}
function forget(e: FocusEvent) { delete (e.currentTarget as HTMLElement).dataset.pointer; }
</script>
<template>
  <div ref="track" class="divider-track">
    <div class="pane-divider" role="separator" tabindex="0" aria-orientation="vertical"
      :aria-label="label" :aria-valuemin="min" :aria-valuemax="maximum" :aria-valuenow="size" :aria-valuetext="`${size} 像素`"
      :title="`${label}：拖动或按左右方向键，Home / End 调到边界`"
      @pointerdown.prevent="begin" @pointermove="move" @pointerup="finish" @lostpointercapture="finish" @keydown="keydown" @blur="forget" />
  </div>
</template>
<style scoped>
.divider-track { position: relative; min-width: 0; }
.pane-divider { position: absolute; z-index: 10; inset: 0 -5px; cursor: col-resize; touch-action: none; user-select: none; }
.pane-divider::after { content: ''; position: absolute; inset: 0 4px; border-radius: 999px; transition: background-color 0.15s ease; }
/* [data-pointer] marks a focus that came from the mouse or a finger: keep it, but do not keep the highlight. */
.pane-divider:hover::after, .pane-divider:active::after, .pane-divider:focus-visible:not([data-pointer])::after { background: var(--accent); }
.pane-divider:focus-visible { outline: none; }
@media(max-width:720px){.divider-track{display:none}}
</style>
