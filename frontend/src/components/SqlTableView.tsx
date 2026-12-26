/** Clean tabular SQL result renderer with NULL pills & optional expected-row mismatch highlighting. */

function cellEqual(a: unknown, b: unknown): boolean {
  if (a === null || a === undefined || b === null || b === undefined) {
    return (a === null || a === undefined) && (b === null || b === undefined);
  }
  if (typeof a === 'number' && typeof b === 'number') {
    return Math.abs(a - b) < 1e-6;
  }
  return String(a) === String(b);
}

export function SqlTableView({
  title,
  headers,
  rows,
  rowCount,
  truncated,
  compareRows,
}: {
  title?: string;
  headers?: string[] | null;
  rows: unknown[][];
  rowCount?: number;
  truncated?: boolean;
  compareRows?: unknown[][] | null;
}) {
  const colCount = headers?.length || rows[0]?.length || 0;
  const cols =
    headers && headers.length > 0
      ? headers
      : Array.from({ length: colCount }, (_, i) => `col_${i + 1}`);

  return (
    <div className="overflow-hidden rounded-xl border border-[#122B24]/12 bg-white">
      {(title || rowCount !== undefined) && (
        <div className="flex items-center justify-between border-b border-[#122B24]/8 bg-[#F7FAF8] px-3 py-1.5 text-[11px]">
          <span className="font-semibold text-[#154A3A]">{title || '查询结果'}</span>
          <span className="text-[#657975] tabular-nums">
            {rowCount ?? rows.length} 行{truncated ? '（仅展示前 200 行）' : ''}
          </span>
        </div>
      )}
      {rows.length === 0 ? (
        <div className="px-3 py-4 text-center text-xs text-[#657975]">（返回 0 行）</div>
      ) : (
        <div className="custom-scroll max-h-52 overflow-auto">
          <table className="w-full border-collapse text-left font-mono text-xs tabular-nums">
            <thead className="sticky top-0 z-10 bg-[#EDF5F0] text-[#154A3A]">
              <tr>
                {cols.map((h, i) => (
                  <th key={i} className="whitespace-nowrap border-b border-[#122B24]/10 px-3 py-1.5 font-semibold">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-[#122B24]/6">
              {rows.map((r, ri) => (
                <tr key={ri} className="hover:bg-[#F9FBFA]">
                  {cols.map((_, ci) => {
                    const val = r[ci];
                    const mismatch =
                      compareRows &&
                      (ri >= compareRows.length || !cellEqual(val, compareRows[ri]?.[ci]));
                    return (
                      <td
                        key={ci}
                        className={`whitespace-nowrap px-3 py-1.5 ${
                          mismatch ? 'bg-[#FFF0F1] font-semibold text-[#9D2E3C]' : 'text-[#152522]'
                        }`}
                      >
                        {val === null || val === undefined ? (
                          <span className="rounded bg-[#EFF3F1] px-1.5 py-0.5 text-[10px] italic text-[#7A8C88]">
                            NULL
                          </span>
                        ) : (
                          String(val)
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
