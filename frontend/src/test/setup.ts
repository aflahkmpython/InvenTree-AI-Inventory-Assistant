import '@testing-library/jest-dom/vitest';

import * as LinguiCore from '@lingui/core';
import * as LinguiReact from '@lingui/react';
import * as MantineCore from '@mantine/core';
import * as MantineNotifications from '@mantine/notifications';
import { cleanup } from '@testing-library/react';
import * as React from 'react';
import * as ReactDOM from 'react-dom';
import { afterEach, vi } from 'vitest';

// InvenTree provides these libraries to plugins as globals, and @inventreedb/ui reads
// them when it is imported. Setup files run before the test files are imported.
Object.assign(window, {
  React,
  ReactDOM,
  MantineCore,
  MantineNotifications,
  LinguiCore,
  LinguiReact
});

// Browser features which Mantine uses, and jsdom does not provide
Object.defineProperty(window, 'matchMedia', {
  writable: true,
  value: (query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false
  })
});
window.ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
};
Element.prototype.scrollIntoView = vi.fn();
window.HTMLElement.prototype.scrollTo = vi.fn();

afterEach(() => {
  cleanup();
  window.history.replaceState(null, '', '/');
  window.localStorage.clear();
});
