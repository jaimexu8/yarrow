import { describe, expect, it } from 'vitest';
import { scrollElementInViewerPane } from './viewerScroll';

describe('scrollElementInViewerPane', () => {
  it('scrolls only the viewer pane, not the window', () => {
    const pane = document.createElement('div');
    pane.setAttribute('data-viewer-scroll', '');
    Object.defineProperty(pane, 'scrollTop', {
      configurable: true,
      writable: true,
      value: 0,
    });
    pane.getBoundingClientRect = () => ({
      top: 100,
      height: 400,
      bottom: 500,
      left: 0,
      right: 0,
      width: 0,
      x: 0,
      y: 100,
      toJSON() {},
    });

    const target = document.createElement('div');
    Object.defineProperty(target, 'offsetParent', {
      configurable: true,
      get: () => pane,
    });
    target.getBoundingClientRect = () => ({
      top: 500,
      height: 40,
      bottom: 540,
      left: 0,
      right: 0,
      width: 0,
      x: 0,
      y: 500,
      toJSON() {},
    });
    pane.appendChild(target);
    document.body.appendChild(pane);

    const windowScrollY = window.scrollY;
    scrollElementInViewerPane(target, 'center');

    // Center of target is 520; center of pane is 300; delta = 220
    expect(pane.scrollTop).toBe(220);
    expect(window.scrollY).toBe(windowScrollY);

    pane.remove();
  });

  it('no-ops when the element is outside a viewer pane', () => {
    const orphan = document.createElement('div');
    Object.defineProperty(orphan, 'offsetParent', {
      configurable: true,
      get: () => document.body,
    });
    orphan.getBoundingClientRect = () => ({
      top: 500,
      height: 40,
      bottom: 540,
      left: 0,
      right: 0,
      width: 0,
      x: 0,
      y: 500,
      toJSON() {},
    });
    document.body.appendChild(orphan);

    expect(() => scrollElementInViewerPane(orphan, 'center')).not.toThrow();
    orphan.remove();
  });
});
