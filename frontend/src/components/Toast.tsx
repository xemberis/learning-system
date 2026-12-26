import { CheckCircle2, Info, AlertTriangle, XCircle } from 'lucide-react';

export interface ToastItem {
  id: number;
  message: string;
  tone: 'success' | 'info' | 'warning' | 'error';
}

export function ToastViewport({ items }: { items: ToastItem[] }) {
  if (items.length === 0) return null;
  return (
    <div
      className="pointer-events-none fixed bottom-5 right-5 z-[60] flex max-w-sm flex-col gap-2"
      aria-live="polite"
    >
      {items.map((item) => {
        const Icon =
          item.tone === 'success'
            ? CheckCircle2
            : item.tone === 'warning'
              ? AlertTriangle
              : item.tone === 'error'
                ? XCircle
                : Info;
        const colors =
          item.tone === 'success'
            ? 'border-[#B8DCCB] bg-[#133B30]/95 text-white'
            : item.tone === 'warning'
              ? 'border-[#F0D7A2] bg-[#FFF8E8]/95 text-[#7A4D0B]'
              : item.tone === 'error'
                ? 'border-[#F2C7CC] bg-[#FFF0F1]/95 text-[#9D2E3C]'
                : 'border-[#122B24]/15 bg-white/95 text-[#152522]';
        return (
          <div
            key={item.id}
            className={`toast-in flex items-center gap-2 rounded-xl border px-3.5 py-2.5 text-xs font-semibold shadow-lg backdrop-blur-md ${colors}`}
          >
            <Icon className="h-4 w-4 shrink-0" />
            <span>{item.message}</span>
          </div>
        );
      })}
    </div>
  );
}
