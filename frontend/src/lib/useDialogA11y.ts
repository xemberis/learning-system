import { useLayoutEffect, type RefObject } from 'react';

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not(:disabled)',
  'input:not(:disabled)',
  'textarea:not(:disabled)',
  'select:not(:disabled)',
  '[tabindex]:not([tabindex="-1"])',
].join(', ');

function getFocusable(root: HTMLElement): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
    (el) => el.offsetParent !== null || el === document.activeElement,
  );
}

function canRestore(el: Element | null): el is HTMLElement | SVGElement {
  return (el instanceof HTMLElement || el instanceof SVGElement) && el.isConnected &&
    !el.matches(':disabled') && el.getClientRects().length > 0 && getComputedStyle(el).visibility === 'visible';
}

function returnTarget(origin: Element | null) {
  if (canRestore(origin)) return origin;
  const peer = origin?.getAttribute('data-focus-peer');
  if (!peer) return;
  const visible = Array.from(document.querySelectorAll<HTMLElement>('[data-focus-peer]')).filter(canRestore);
  // On mobile, the shortcuts button lives inside the closed navigation drawer.
  return visible.find(el => el.dataset.focusPeer === peer) ??
    (peer === 'shortcuts' ? visible.find(el => el.dataset.focusPeer === 'navigation') : undefined);
}

// Drawers and dialogs may overlap. Only the first layer owns the original scroll state.
const layers: { container: HTMLElement; returnTo: Element | null }[] = [];
let originalOverflow = '';

export function useDialogA11y(
  open: boolean,
  containerRef: RefObject<HTMLElement | null>,
  setOpen: (open: boolean) => void,
  toggle?: 'commands' | 'shortcuts',
) {
  useLayoutEffect(() => {
    const container = containerRef.current;
    if (!open || !container) return;

    const layer = { container, returnTo: document.activeElement };
    if (!layers.length) {
      originalOverflow = document.body.style.overflow;
      document.body.style.overflow = 'hidden';
    }
    layers.push(layer);
    const initial = container.querySelector<HTMLElement>('[data-autofocus]');
    (initial ?? getFocusable(container)[0] ?? container).focus({ preventScroll: true });

    const onKeyDown = (e: KeyboardEvent) => {
      if (layers.at(-1) !== layer) return;
      // React handlers inside the dialog run first. Keep page shortcuts on window out.
      e.stopPropagation();
      if (e.isComposing) return;
      const commandKey = (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k';
      if (commandKey) e.preventDefault();
      if (e.key === 'Escape' || (toggle === 'commands' && commandKey) ||
          (toggle === 'shortcuts' && e.key === '?')) {
        e.preventDefault();
        if (!e.repeat) setOpen(false);
        return;
      }
      if (e.key !== 'Tab') return;
      const focusables = getFocusable(container);
      if (focusables.length === 0) {
        e.preventDefault();
        return;
      }
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      const active = document.activeElement as HTMLElement | null;

      if (e.shiftKey) {
        if (!active || active === first || !container.contains(active)) {
          e.preventDefault();
          last.focus();
        }
      } else if (!active || active === last || !container.contains(active)) {
        e.preventDefault();
        first.focus();
      }
    };

    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      const index = layers.indexOf(layer);
      const above = layers[index + 1];
      layers.splice(index, 1);
      if (!layers.length) document.body.style.overflow = originalOverflow;
      if (above) {
        // Keep the opener's identity when its drawer is removed during a resize.
        if (container.contains(above.returnTo) && !above.returnTo?.hasAttribute('data-focus-peer')) {
          above.returnTo = layer.returnTo;
        }
        return;
      }
      returnTarget(layer.returnTo)?.focus({ preventScroll: true });
    };
  }, [open, containerRef, setOpen, toggle]);
}
