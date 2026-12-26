import { useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { problemUrl } from '../lib/api';
import { fetchCached } from '../lib/cache';
import { PracticeSkeleton } from '../components/Skeleton';

interface CourseTopicsRes {
  topics: Array<{
    slug: string;
    title: string;
    problems: Array<{ id: string; status: string }>;
  }>;
}

export function CourseEntryPage() {
  const { lang = 'python' } = useParams();
  const navigate = useNavigate();
  const [error, setError] = useState('');

  useEffect(() => {
    let cancelled = false;
    fetchCached<CourseTopicsRes>(`/api/courses/${encodeURIComponent(lang)}/topics`, { staleMs: 60000 })
      .then((res) => {
        if (cancelled) return;
        for (const t of res.topics || []) {
          const pending = t.problems.find((p) => p.status !== 'solved');
          if (pending) {
            navigate(problemUrl(lang, pending.id), { replace: true });
            return;
          }
        }
        const first = res.topics?.[0]?.problems?.[0];
        if (first) {
          navigate(problemUrl(lang, first.id), { replace: true });
        } else {
          setError('该课程暂无可用题目。');
        }
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : '加载课程失败');
      });
    return () => {
      cancelled = true;
    };
  }, [lang, navigate]);

  if (error) {
    return <div className="p-6 text-sm text-[#C83E4D]">{error}</div>;
  }
  return <PracticeSkeleton />;
}
