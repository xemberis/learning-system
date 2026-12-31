import { useRef } from 'react';
import { X, Keyboard } from 'lucide-react';
import { useApp } from '../context/AppContext';
import { useDialogA11y } from '../lib/useDialogA11y';

const GROUPS = [
  {
    title: '全局导航',
    items: [
      { keys: ['Ctrl', 'K'], desc: '打开命令面板（搜题 / 快捷操作）' },
      { keys: ['G', 'H'], desc: '前往主页工作台' },
      { keys: ['G', 'P'], desc: '前往学习路径' },
      { keys: ['G', 'M'], desc: '前往错题与复习' },
      { keys: ['G', 'C'], desc: '前往找题与草稿' },
      { keys: ['G', 'D'], desc: '前往学习面板' },
      { keys: ['['], desc: '展开 / 收拢侧边栏' },
      { keys: ['?'], desc: '打开 / 关闭快捷键说明' },
    ],
  },
  {
    title: '编程工作台',
    items: [
      { keys: ['Ctrl', "'"], desc: '试运行（沙箱输出，不记错题）' },
      { keys: ['Ctrl', '↵'], desc: '提交判题（正式记录进度）' },
      { keys: ['Ctrl', 'S'], desc: '保存本机持久草稿' },
      { keys: ['Ctrl', 'F'], desc: '编辑器内查找与替换' },
      { keys: ['Z'], desc: '切换全屏专注模式（编辑区外）' },
      { keys: ['Alt', '→'], desc: '通过后进入下一题' },
    ],
  },
];

export function ShortcutsModal() {
  const { shortcutsOpen, setShortcutsOpen } = useApp();
  const dialogRef = useRef<HTMLDivElement | null>(null);

  useDialogA11y(shortcutsOpen, dialogRef, setShortcutsOpen, 'shortcuts');

  if (!shortcutsOpen) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/35 px-4"
      onClick={() => setShortcutsOpen(false)}
      role="dialog"
      aria-modal="true"
      aria-label="键盘快捷键说明"
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        className="custom-scroll max-h-[85vh] w-full max-w-2xl overflow-y-auto rounded-xl border border-[#102821]/15 bg-white shadow-2xl focus:outline-none"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="sticky top-0 z-10 flex items-center justify-between border-b border-[#102821]/8 bg-white px-5 py-3.5">
          <div className="flex items-center gap-2 text-sm font-bold text-[#13221F]">
            <Keyboard className="h-4 w-4 text-[#1F6852]" />
            <span>键盘快捷键</span>
          </div>
          <button
            type="button"
            onClick={() => setShortcutsOpen(false)}
            className="rounded-lg p-1 text-[#536863] transition-colors hover:bg-[#EAF4EE]"
            aria-label="关闭快捷键窗口"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="grid gap-6 p-5 sm:grid-cols-2">
          {GROUPS.map((g) => (
            <div key={g.title} className="space-y-2.5">
              <div className="text-[11px] font-bold tracking-wider text-[#5C706B] uppercase">{g.title}</div>
              <div className="space-y-2">
                {g.items.map((item) => (
                  <div key={item.desc} className="flex items-center justify-between gap-2 text-xs">
                    <span className="min-w-0 break-words text-[#3B504B]">{item.desc}</span>
                    <span className="flex shrink-0 items-center gap-1">
                      {item.keys.map((k, idx) => (
                        <kbd
                          key={idx}
                          className="rounded-md border border-[#102821]/14 bg-[#F4F6F5] px-1.5 py-0.5 font-mono text-[10.5px] font-semibold text-[#13221F]"
                        >
                          {k}
                        </kbd>
                      ))}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
