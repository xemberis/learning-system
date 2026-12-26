import { useState } from 'react';
import { AlertTriangle, RotateCw } from 'lucide-react';
import { useApp } from '../context/AppContext';
import { api } from '../lib/api';

export function PendingBanner() {
  const { pendingSaves, forgetPending, refreshBootstrap } = useApp();
  const entries = Object.values(pendingSaves);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [error, setError] = useState('');

  if (entries.length === 0) return null;

  const retry = async (item: (typeof entries)[number]) => {
    const key = `${item.lang}::${item.pid}`;
    setBusyKey(key);
    setError('');
    try {
      const res = await api.post<{ saved: boolean }>('/api/practice/save-pending', item);
      if (res.saved) {
        forgetPending(item.lang, item.pid);
        refreshBootstrap();
      } else {
        setError('仍然无法写入进度，原判定已保留，请稍后再试。');
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : '补存失败，请稍后重试。');
    } finally {
      setBusyKey(null);
    }
  };

  return (
    <div className="mb-4 rounded-xl border border-[#E5C687] bg-[#FFF9EC] px-4 py-3 text-sm text-[#704A0B]">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 font-semibold">
          <AlertTriangle className="h-4 w-4 text-[#B76E00]" />
          <span>待保存判定 · {entries.length} 份（刷新或退出前请补存，不重跑代码或 AI）</span>
        </div>
      </div>
      {error && <div className="mt-1 text-xs text-[#C83E4D]">{error}</div>}
      <div className="mt-2 space-y-2">
        {entries.map((item) => {
          const key = `${item.lang}::${item.pid}`;
          return (
            <div
              key={key}
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#F0D7A2] bg-white px-3 py-2"
            >
              <div className="min-w-0">
                <span className="font-medium text-[#192C2A]">{item.title}</span>
                <span className="ml-2 text-xs text-[#526664]">
                  {item.passed ? '通过' : '未通过'} · {item.pid}
                </span>
              </div>
              <button
                type="button"
                disabled={busyKey === key}
                onClick={() => retry(item)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-[#216651] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#174B3D] disabled:opacity-60"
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
