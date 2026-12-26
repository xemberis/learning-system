/// <reference types="vite/client" />

declare module '@codemirror/legacy-modes/mode/r' {
  import type { StreamParser } from '@codemirror/language';
  export const r: StreamParser<unknown>;
}
