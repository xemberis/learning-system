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
      className="pointer-events-none fixed bottom-4 left-4 right-4 z-[60] flex flex-col gap-2 sm:bottom-5 sm:left-auto sm:right-5 sm:max-w-sm"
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
            ? 'border-[#1E5646] bg-[#143D32] text-white'
            : item.tone === 'warning'
              ? 'border-[#E5C687] bg-[#FFFBF2] text-[#704A0B]'
              : item.tone === 'error'
                ? 'border-[#F2C7CC] bg-[#FFF5F5] text-[#9D2E3C]'
                : 'border-[#102821]/14 bg-white text-[#13221F]';
        return (
          <div
            key={item.id}
            className={`toast-in flex items-center gap-2 rounded-lg border px-3.5 py-2.5 text-xs font-semibold shadow-lg ${colors}`}
          >
            <Icon className="h-4 w-4 shrink-0" />
            <span className="min-w-0 break-words">{item.message}</span>
          </div>
        );
      })}
    </div>
  );
}
