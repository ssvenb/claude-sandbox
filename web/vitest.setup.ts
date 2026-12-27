// Each test's components go once it is over (the testing library does it itself only where vitest's globals are on).
import { cleanup } from '@testing-library/react';
import { afterEach } from 'vitest';

afterEach(cleanup);

// jsdom has no matchMedia: no media query matches (a desk, by day, with a mouse).
window.matchMedia ??= (query: string) => ({
  matches: false, media: query, onchange: null,
  addEventListener: () => {}, removeEventListener: () => {}, addListener: () => {}, removeListener: () => {}, dispatchEvent: () => false,
});

// Nor does it scroll.
Element.prototype.scrollIntoView ??= () => {};

// Nor see a size change.
globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} };

// Nor do its dialogs open or close.
HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.open = true; };
HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.open = false; };
