import React, { useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { Copy, Check } from 'lucide-react';

function CopyableCodeBlock({ language, raw }: { language: string; raw: string }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = () => {
    navigator.clipboard?.writeText(raw).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  };

  return (
    <div className="my-3 overflow-hidden rounded-lg border border-[#1E312C] bg-[#101917]">
      <div className="flex items-center justify-between border-b border-white/8 bg-[#15221F] px-3 py-1.5 text-[11px] text-[#9BB8AE]">
        <span className="font-mono uppercase">{language || 'code'}</span>
        <button
          type="button"
          onClick={handleCopy}
          className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-medium text-[#C3DFD5] transition-colors hover:bg-white/10 hover:text-white"
        >
          {copied ? <Check className="h-3 w-3 text-[#6CE0B2]" /> : <Copy className="h-3 w-3" />}
          {copied ? '已复制' : '复制'}
        </button>
      </div>
      <pre className="!m-0 !rounded-none !border-0 !bg-transparent !px-4 !py-3">
        <code className="font-mono text-xs leading-5 text-[#E4EFEA]">{raw}</code>
      </pre>
    </div>
  );
}

export function MarkdownView({ content, className = '' }: { content: string; className?: string }) {
  return (
    <div className={`prose-body ${className}`}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          pre({ children }) {
            const child = React.Children.only(children) as React.ReactElement<{
              className?: string;
              children?: React.ReactNode;
            }>;
            const cls = child?.props?.className || '';
            const langMatch = /language-([\w-]+)/.exec(cls);
            const raw = String(child?.props?.children ?? '').replace(/\n$/, '');
            return <CopyableCodeBlock language={langMatch?.[1] || ''} raw={raw} />;
          },
          table({ children }) {
            return (
              <div className="prose-table-wrap custom-scroll my-3 max-w-full overflow-x-auto rounded-lg border border-[#102821]/10">
                <table className="!my-0">{children}</table>
              </div>
            );
          },
        }}
      >
        {content || ''}
      </ReactMarkdown>
    </div>
  );
}
