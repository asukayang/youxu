import { expect, test, vi } from 'vitest';
import { attachAutosize } from '../src/autosize';

function fixture() {
  let content = 26;
  const listeners = new Map<string, () => void>();
  let resized = () => {};
  const disconnect = vi.fn();
  const el = {
    style: { height: '', overflowY: '' }, clientWidth: 400,
    get scrollHeight() { return content; },
    ownerDocument: { defaultView: {
      getComputedStyle: () => ({ borderTopWidth: '1px', borderBottomWidth: '1px', boxSizing: 'border-box' }),
      ResizeObserver: class {
        constructor(cb: () => void) { resized = cb; }
        observe() {} disconnect = disconnect;
      },
    } },
    addEventListener: (name: string, cb: () => void) => listeners.set(name, cb),
    removeEventListener: (name: string) => listeners.delete(name),
  };
  return { el: el as unknown as HTMLTextAreaElement, listeners, disconnect,
    content: (height: number) => { content = height; }, width: (width: number) => { el.clientWidth = width; }, resize: () => resized() };
}

test('typing and deleting resize the same textarea in both directions', () => {
  const f = fixture(); const controller = attachAutosize(f.el)!;
  expect(f.el.style.height).toBe('28px');
  f.content(80); f.listeners.get('input')!();
  expect(f.el.style.height).toBe('82px');
  f.content(26); controller.update();
  expect(f.el.style.height).toBe('28px');
  expect(f.el.style.overflowY).toBe('auto');
  controller.destroy();
});

test('width changes remeasure wrapping; height-only resize does not loop', () => {
  const f = fixture(); const controller = attachAutosize(f.el)!;
  f.content(100); f.width(200); f.resize();
  expect(f.el.style.height).toBe('102px');
  f.content(500); f.resize();
  expect(f.el.style.height).toBe('102px');
  controller.destroy();
});

test('unmount releases the input listener and resize observer', () => {
  const f = fixture(); const controller = attachAutosize(f.el)!;
  controller.destroy();
  expect(f.listeners.has('input')).toBe(false);
  expect(f.disconnect).toHaveBeenCalledOnce();
});
