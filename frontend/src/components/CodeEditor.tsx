import React, { useEffect, useRef } from 'react';
import {
  Compartment,
  EditorState,
  Prec,
  StateEffect,
  StateField,
  type Extension,
} from '@codemirror/state';
import {
  Decoration,
  type DecorationSet,
  EditorView,
  crosshairCursor,
  drawSelection,
  highlightActiveLine,
  highlightActiveLineGutter,
  highlightSpecialChars,
  keymap,
  lineNumbers,
  rectangularSelection,
} from '@codemirror/view';
import {
  HighlightStyle,
  StreamLanguage,
  bracketMatching,
  foldGutter,
  foldKeymap,
  indentOnInput,
  indentUnit,
  syntaxHighlighting,
} from '@codemirror/language';
import { defaultKeymap, history, historyKeymap, indentWithTab } from '@codemirror/commands';
import { highlightSelectionMatches, searchKeymap } from '@codemirror/search';
import { closeBrackets, closeBracketsKeymap } from '@codemirror/autocomplete';
import { python } from '@codemirror/lang-python';
import { sql } from '@codemirror/lang-sql';
import { r as rMode } from '@codemirror/legacy-modes/mode/r';
import { tags as t } from '@lezer/highlight';

const setErrorLineEffect = StateEffect.define<number | null>();

const errorLineField = StateField.define<DecorationSet>({
  create() {
    return Decoration.none;
  },
  update(deco, tr) {
    if (tr.docChanged) {
      // Clear stale error line highlight as soon as the learner edits the code
      return Decoration.none;
    }
    for (const e of tr.effects) {
      if (e.is(setErrorLineEffect)) {
        if (e.value == null || e.value < 1 || e.value > tr.state.doc.lines) {
          return Decoration.none;
        }
        const line = tr.state.doc.line(e.value);
        return Decoration.set([Decoration.line({ class: 'cm-error-line' }).range(line.from)]);
      }
    }
    return deco;
  },
  provide: (f) => EditorView.decorations.from(f),
});

const darkHighlight = HighlightStyle.define([
  { tag: [t.comment, t.lineComment, t.blockComment], color: '#6F8E84', fontStyle: 'italic' },
  { tag: [t.keyword, t.controlKeyword, t.operatorKeyword, t.definitionKeyword], color: '#6CE0B2', fontWeight: '600' },
  { tag: [t.string, t.special(t.string)], color: '#F3C979' },
  { tag: [t.number, t.bool, t.null, t.atom], color: '#93C5FD' },
  { tag: [t.function(t.variableName), t.function(t.propertyName)], color: '#7DD3FC' },
  { tag: [t.className, t.typeName, t.definition(t.typeName)], color: '#A5F3FC' },
  { tag: [t.operator, t.punctuation], color: '#94B8AC' },
  { tag: [t.variableName, t.propertyName], color: '#E4EFEA' },
]);

const lightHighlight = HighlightStyle.define([
  { tag: [t.comment, t.lineComment, t.blockComment], color: '#6B827B', fontStyle: 'italic' },
  { tag: [t.keyword, t.controlKeyword, t.operatorKeyword, t.definitionKeyword], color: '#154A3A', fontWeight: '650' },
  { tag: [t.string, t.special(t.string)], color: '#9A5B13' },
  { tag: [t.number, t.bool, t.null, t.atom], color: '#1D4ED8' },
  { tag: [t.function(t.variableName), t.function(t.propertyName)], color: '#0F5C75' },
  { tag: [t.className, t.typeName], color: '#1E604A' },
  { tag: [t.operator, t.punctuation], color: '#4E6B62' },
  { tag: [t.variableName, t.propertyName], color: '#152522' },
]);

function buildTheme(mode: 'dark' | 'light', fontSize: number): Extension {
  const dark = mode === 'dark';
  const base = EditorView.theme(
    {
      '&': {
        height: '100%',
        fontSize: `${fontSize}px`,
        backgroundColor: dark ? '#101917' : '#FAFDFB',
        color: dark ? '#E4EFEA' : '#152522',
      },
      '.cm-scroller': {
        overflow: 'auto',
        fontFamily: '"Cascadia Code", "JetBrains Mono", Consolas, monospace',
        lineHeight: `${Math.round(fontSize * 1.62)}px`,
        paddingTop: '6px',
        paddingBottom: '10px',
      },
      '.cm-content': {
        caretColor: dark ? '#6CE0B2' : '#1F6852',
        padding: '4px 0',
      },
      '.cm-cursor, .cm-dropCursor': {
        borderLeftColor: dark ? '#6CE0B2' : '#1F6852',
        borderLeftWidth: '2px',
      },
      '&.cm-focused .cm-selectionBackground, .cm-selectionBackground, .cm-content ::selection': {
        backgroundColor: dark ? 'rgba(31, 104, 82, 0.42)' : 'rgba(31, 104, 82, 0.18)',
      },
      '.cm-gutters': {
        backgroundColor: dark ? '#101917' : '#FAFDFB',
        color: dark ? '#4D6B62' : '#8CA39B',
        borderRight: dark ? '1px solid #1C2E2A' : '1px solid #E5EFEA',
        paddingRight: '4px',
      },
      '.cm-activeLine': {
        backgroundColor: dark ? 'rgba(31, 104, 82, 0.14)' : 'rgba(31, 104, 82, 0.06)',
      },
      '.cm-activeLineGutter': {
        backgroundColor: dark ? 'rgba(31, 104, 82, 0.18)' : 'rgba(31, 104, 82, 0.09)',
        color: dark ? '#9AD4BD' : '#154A3A',
        fontWeight: '600',
      },
      '.cm-matchingBracket': {
        backgroundColor: dark ? 'rgba(108, 224, 178, 0.22)' : 'rgba(31, 104, 82, 0.18)',
        outline: dark ? '1px solid rgba(108, 224, 178, 0.45)' : '1px solid rgba(31, 104, 82, 0.4)',
        borderRadius: '2px',
      },
      '.cm-panels': {
        backgroundColor: dark ? '#15221F' : '#F2F6F4',
        color: dark ? '#E4EFEA' : '#152522',
        borderTop: dark ? '1px solid #233833' : '1px solid #D8E4DD',
      },
      '.cm-searchMatch': {
        backgroundColor: dark ? 'rgba(243, 201, 121, 0.28)' : 'rgba(243, 201, 121, 0.45)',
      },
      '&.cm-focused': {
        outline: 'none',
      },
    },
    { dark },
  );
  return [base, syntaxHighlighting(dark ? darkHighlight : lightHighlight)];
}

function languageExtension(lang: string): Extension {
  switch (lang) {
    case 'python':
    case 'agent_dev':
      return python();
    case 'sql':
      return sql();
    case 'r':
      return StreamLanguage.define(rMode);
    default:
      return [];
  }
}

export interface CodeEditorProps {
  value: string;
  lang: string;
  onChange: (value: string) => void;
  onRunShortcut?: () => void;
  onSubmitShortcut?: () => void;
  onSaveDraftShortcut?: () => void;
  readOnly?: boolean;
  themeMode?: 'dark' | 'light';
  fontSize?: number;
  errorLine?: number | null;
}

class EditorErrorBoundary extends React.Component<
  { fallback: React.ReactNode; children: React.ReactNode },
  { hasError: boolean }
> {
  constructor(props: { fallback: React.ReactNode; children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false };
  }
  static getDerivedStateFromError() {
    return { hasError: true };
  }
  render() {
    return this.state.hasError ? this.props.fallback : this.props.children;
  }
}

function CodeMirrorHost({
  value,
  lang,
  onChange,
  onRunShortcut,
  onSubmitShortcut,
  onSaveDraftShortcut,
  readOnly = false,
  themeMode = 'dark',
  fontSize = 14,
  errorLine = null,
}: CodeEditorProps) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const viewRef = useRef<EditorView | null>(null);

  const onChangeRef = useRef(onChange);
  const runRef = useRef(onRunShortcut);
  const submitRef = useRef(onSubmitShortcut);
  const draftRef = useRef(onSaveDraftShortcut);

  const themeComp = useRef(new Compartment());
  const langComp = useRef(new Compartment());
  const readOnlyComp = useRef(new Compartment());
  const wrapComp = useRef(new Compartment());

  useEffect(() => {
    onChangeRef.current = onChange;
  }, [onChange]);
  useEffect(() => {
    runRef.current = onRunShortcut;
  }, [onRunShortcut]);
  useEffect(() => {
    submitRef.current = onSubmitShortcut;
  }, [onSubmitShortcut]);
  useEffect(() => {
    draftRef.current = onSaveDraftShortcut;
  }, [onSaveDraftShortcut]);

  // Mount CodeMirror 6 once
  useEffect(() => {
    const parent = hostRef.current;
    if (!parent) return;

    const customKeys = Prec.highest(
      keymap.of([
        {
          key: "Mod-'",
          run: () => {
            runRef.current?.();
            return true;
          },
        },
        {
          key: 'Mod-Enter',
          run: () => {
            submitRef.current?.();
            return true;
          },
        },
        {
          key: 'Mod-s',
          run: () => {
            draftRef.current?.();
            return true;
          },
        },
      ]),
    );

    const state = EditorState.create({
      doc: value,
      extensions: [
        lineNumbers(),
        highlightActiveLineGutter(),
        highlightSpecialChars(),
        history(),
        foldGutter(),
        drawSelection(),
        indentOnInput(),
        bracketMatching(),
        closeBrackets(),
        rectangularSelection(),
        crosshairCursor(),
        highlightActiveLine(),
        highlightSelectionMatches(),
        indentUnit.of('    '),
        errorLineField,
        customKeys,
        keymap.of([
          ...closeBracketsKeymap,
          ...defaultKeymap,
          ...searchKeymap,
          ...historyKeymap,
          ...foldKeymap,
          indentWithTab,
        ]),
        themeComp.current.of(buildTheme(themeMode, fontSize)),
        langComp.current.of(languageExtension(lang)),
        readOnlyComp.current.of(EditorState.readOnly.of(readOnly)),
        wrapComp.current.of(lang === 'sql' ? EditorView.lineWrapping : []),
        EditorView.updateListener.of((update) => {
          if (update.docChanged) {
            onChangeRef.current(update.state.doc.toString());
          }
        }),
      ],
    });

    const view = new EditorView({ state, parent });
    viewRef.current = view;
    return () => {
      view.destroy();
      viewRef.current = null;
    };
  }, []);

  // Sync external value changes (e.g. switching problem / reset / restore draft)
  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    const cur = view.state.doc.toString();
    if (cur !== value) {
      view.dispatch({
        changes: { from: 0, to: cur.length, insert: value },
      });
    }
  }, [value]);

  // Hot-swap theme & fontSize without destroying undo history
  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    view.dispatch({
      effects: themeComp.current.reconfigure(buildTheme(themeMode, fontSize)),
    });
  }, [themeMode, fontSize]);

  // Hot-swap language & line wrap
  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    view.dispatch({
      effects: [
        langComp.current.reconfigure(languageExtension(lang)),
        wrapComp.current.reconfigure(lang === 'sql' ? EditorView.lineWrapping : []),
      ],
    });
  }, [lang]);

  // Hot-swap readOnly
  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    view.dispatch({
      effects: readOnlyComp.current.reconfigure(EditorState.readOnly.of(readOnly)),
    });
  }, [readOnly]);

  // Highlight & scroll to error line
  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    const effects: StateEffect<unknown>[] = [setErrorLineEffect.of(errorLine)];
    if (errorLine != null && errorLine >= 1 && errorLine <= view.state.doc.lines) {
      const line = view.state.doc.line(errorLine);
      effects.push(EditorView.scrollIntoView(line.from, { y: 'center' }));
    }
    view.dispatch({ effects });
  }, [errorLine]);

  return <div ref={hostRef} className="h-full w-full" aria-label="代码编辑器" />;
}

export function CodeEditor(props: CodeEditorProps) {
  const isLight = props.themeMode === 'light';
  const fallback = (
    <textarea
      value={props.value}
      onChange={(e) => props.onChange(e.target.value)}
      readOnly={props.readOnly}
      spellCheck={false}
      style={{ fontSize: props.fontSize || 14 }}
      onKeyDown={(e) => {
        if ((e.ctrlKey || e.metaKey) && e.key === "'") {
          e.preventDefault();
          props.onRunShortcut?.();
        } else if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
          e.preventDefault();
          props.onSubmitShortcut?.();
        } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
          e.preventDefault();
          props.onSaveDraftShortcut?.();
        }
      }}
      className={`h-full w-full resize-none rounded-lg p-3.5 font-mono leading-6 focus:outline-none ${
        isLight ? 'bg-[#FAFDFB] text-[#152522]' : 'bg-[#101917] text-[#E4EFEA]'
      }`}
      aria-label="代码编辑器"
    />
  );

  return (
    <div
      className={`h-full w-full overflow-hidden rounded-lg border ${
        isLight ? 'border-[#D5E1DA] bg-[#FAFDFB]' : 'border-[#1E312C] bg-[#101917]'
      }`}
    >
      <EditorErrorBoundary fallback={fallback}>
        <CodeMirrorHost {...props} />
      </EditorErrorBoundary>
    </div>
  );
}

export default CodeEditor;
