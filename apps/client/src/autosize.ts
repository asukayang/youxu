import type { ObjectDirective } from 'vue';

type Controller = { update: () => void; destroy: () => void };
const controllers = new WeakMap<HTMLTextAreaElement, Controller>();

// Keep v-model and keyboard handling on the original textarea. Only its DOM size changes.
export function attachAutosize(el: HTMLTextAreaElement): Controller | undefined {
  const view = el.ownerDocument?.defaultView;
  if (!view) return;
  const update = () => {
    if (!el.clientWidth) return; // A hidden panel will be measured when it becomes visible.
    const css = view.getComputedStyle(el);
    const border = css.boxSizing === 'border-box'
      ? (parseFloat(css.borderTopWidth) || 0) + (parseFloat(css.borderBottomWidth) || 0) : 0;
    el.style.overflowY = 'hidden';
    el.style.height = '0px'; // Reset first so deletion can shrink, too. CSS retains the minimum height.
    el.style.height = `${el.scrollHeight + border}px`;
    el.style.overflowY = 'auto'; // CSS max-height caps growth; only excess content scrolls.
  };
  let width = el.clientWidth;
  const observer = new view.ResizeObserver(() => {
    const next = el.clientWidth;
    if (next === width) return; // Our own height changes must not create an observer loop.
    width = next;
    update();
  });
  el.addEventListener('input', update);
  observer.observe(el);
  update();
  return { update, destroy() {
    el.removeEventListener('input', update);
    observer.disconnect();
  } };
}

export const vAutosize: ObjectDirective<HTMLTextAreaElement> = {
  mounted(el) {
    const controller = attachAutosize(el);
    if (controller) controllers.set(el, controller);
  },
  // Covers restored drafts, edit forms populated by a request, and clearing after sending.
  updated(el) { controllers.get(el)?.update(); },
  beforeUnmount(el) {
    controllers.get(el)?.destroy();
    controllers.delete(el);
  },
};
