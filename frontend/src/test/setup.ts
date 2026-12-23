import "@testing-library/jest-dom";
import { vi } from "vitest";

// Provide reliable in-memory localStorage (Node 26 exposes an unbacked global localStorage without --localstorage-file)
const _store = new Map<string, string>();
const _memStorage: Storage = {
  get length() {
    return _store.size;
  },
  clear() {
    _store.clear();
  },
  getItem(key: string) {
    return _store.has(key) ? _store.get(key)! : null;
  },
  key(index: number) {
    return Array.from(_store.keys())[index] ?? null;
  },
  removeItem(key: string) {
    _store.delete(key);
  },
  setItem(key: string, value: string) {
    _store.set(key, String(value));
  },
};
Object.defineProperty(globalThis, "localStorage", { value: _memStorage, writable: true, configurable: true });
Object.defineProperty(window, "localStorage", { value: _memStorage, writable: true, configurable: true });

// Stub browser APIs not present in jsdom
Object.defineProperty(window, "matchMedia", {
  writable: true,
  value: vi.fn().mockImplementation((query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  })),
});
if (!HTMLElement.prototype.scrollIntoView) {
  HTMLElement.prototype.scrollIntoView = vi.fn();
}
