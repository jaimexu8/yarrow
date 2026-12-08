const PAGE_SCROLL_MARGIN = 16;

/** Scroll an element inside a viewer pane without moving the page chrome. */
export function scrollElementInViewerPane(
  element: HTMLElement,
  block: 'start' | 'center' = 'center'
): void {
  const container = element.closest<HTMLElement>('[data-viewer-scroll]');
  if (!container || !element.offsetParent) return;

  const elementRect = element.getBoundingClientRect();
  const containerRect = container.getBoundingClientRect();

  if (block === 'center') {
    container.scrollTop +=
      elementRect.top +
      elementRect.height / 2 -
      (containerRect.top + containerRect.height / 2);
    return;
  }

  container.scrollTop +=
    elementRect.top - containerRect.top - PAGE_SCROLL_MARGIN;
}
