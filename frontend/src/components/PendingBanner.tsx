import { useRef, useState } from 'react';
import { AlertTriangle, RotateCw } from 'lucide-react';
import { useApp } from '../context/AppContext';
import { api } from '../lib/api';
import { refreshDashboardAfterPendingSave } from '../lib/cache';

export function PendingBanner() {
  const { pendingSaves, forgetPending, refreshBootstrap, toast } = useApp();
  const entries = Object.entries(pendingSaves);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const retryRef = useRef(false);
  const [error, setError] = useState('');

  if (entries.length === 0) return null;

  const retry = async (key: string, item: (typeof pendingSaves)[string]) => {
    if (retryRef.current) return;
    retryRef.current = true;
    setBusyKey(key);
    setError('');
    try {
      const res = await api.post<{ saved: boolean; history_only: boolean }>('/api/practice/save-pending', item);
      if (res.saved) {
        forgetPending(key);
        refreshDashboardAfterPendingSave();
        refreshBootstrap();
        toast(res.history_only ? '已补存到作答历史，当前进度未变' : '已补存这次判定', 'success');
      } else {
        setError('仍然无法写入进度，原判定已保留，请稍后再试。');
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : '补存失败，请稍后重试。');
    } finally {
      retryRef.current = false;
      setBusyKey(null);
    }
  };

  return (
    <div className="mb-4 overflow-hidden rounded-xl border border-[#E5C687] bg-[#FFFBF2] text-sm text-[#704A0B]">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E5C687]/50 px-4 py-2.5">
        <div className="flex items-center gap-2 text-xs font-semibold">
          <AlertTriangle className="h-4 w-4 shrink-0 text-[#B76E00]" />
          <span>待保存判定 · {entries.length} 份（刷新或退出前请补存，不重跑代码或 AI）</span>
        </div>
      </div>
      {error && <div role="alert" className="border-b border-[#E5C687]/40 px-4 py-2 text-xs text-[#C83E4D]">{error}</div>}
      <div className="divide-y divide-[#E5C687]/45">
        {entries.map(([key, item]) => {
          return (
            <div
              key={key}
              className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5"
            >
              <div className="min-w-0 flex-1 break-words">
                <span className="font-medium text-[#13221F]">{item.title}</span>
                <span className="ml-2 text-xs text-[#536863]">
                  {item.passed ? '通过' : '未通过'} · {item.pid}
                </span>
              </div>
              <button
                type="button"
                disabled={busyKey !== null}
                aria-busy={busyKey === key}
                onClick={() => retry(key, item)}
                className="btn-tactile inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-[#1F6852] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#144435] disabled:opacity-60"
              >
                <RotateCw className={`h-3.5 w-3.5 ${busyKey === key ? 'animate-spin' : ''}`} />
                补存这次判定
              </button>
            </div>
          );
        })}
      </div>
    </div>
  );
}
