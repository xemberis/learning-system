/** Crisp monochrome / duotone course monogram badges replacing inconsistent raw emojis in chrome. */

const COURSE_STYLE: Record<string, { code: string; bg: string; text: string; ring: string }> = {
  python: {
    code: 'PY',
    bg: 'bg-[#E6F4EE]',
    text: 'text-[#155943]',
    ring: 'ring-[#B8DCCB]',
  },
  sql: {
    code: 'SQL',
    bg: 'bg-[#EBF0FA]',
    text: 'text-[#284B8C]',
    ring: 'ring-[#C5D5F2]',
  },
  r: {
    code: 'R',
    bg: 'bg-[#E7F3F7]',
    text: 'text-[#175B73]',
    ring: 'ring-[#B8DCE8]',
  },
  agent_dev: {
    code: 'AI',
    bg: 'bg-[#F8EFE2]',
    text: 'text-[#8B5212]',
    ring: 'ring-[#E8CFA9]',
  },
};

export function CourseBadge({
  lang,
  size = 'sm',
}: {
  lang: string;
  size?: 'xs' | 'sm' | 'md';
}) {
  const style = COURSE_STYLE[lang] || {
    code: lang.slice(0, 2).toUpperCase(),
    bg: 'bg-[#EDF2EF]',
    text: 'text-[#39524B]',
    ring: 'ring-[#CFDCD5]',
  };

  const dims =
    size === 'xs'
      ? 'h-5 min-w-5 px-1 text-[9px] rounded-md'
      : size === 'md'
        ? 'h-9 w-9 text-xs rounded-xl'
        : 'h-6 min-w-6 px-1.5 text-[10px] rounded-lg';

  return (
    <span
      className={`inline-flex shrink-0 items-center justify-center font-mono font-extrabold tracking-tight ring-1 ring-inset ${dims} ${style.bg} ${style.text} ${style.ring}`}
      aria-hidden="true"
    >
      {style.code}
    </span>
  );
}
