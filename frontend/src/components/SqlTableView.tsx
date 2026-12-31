function renderCell(value: unknown) {
  if (value == null) {
    return <span className="rounded bg-[#EFF3F1] px-1.5 py-0.5 text-[10px] italic text-[#4C615C]">NULL</span>;
  }
  if (typeof value === 'object' && 'sql_type' in value && 'text' in value) {
    return (
      <>
        <span className="mr-1 rounded bg-[#EFF3F1] px-1 text-[10px] text-[#526C64]">{String(value.sql_type)}</span>
        {String(value.text)}
      </>
    );
  }
  return String(value);
}

/** The server compares complete results. This table may only contain a preview. */
export function SqlTableView({
  title,
  headers,
  rows,
  rowCount,
  lowerBound,
}: {
  title?: string;
  headers?: string[] | null;
  rows: unknown[][];
  rowCount?: number;
  lowerBound?: boolean;
}) {
  const colCount = headers?.length || rows[0]?.length || 0;
  const cols =
    headers && headers.length > 0
      ? headers
      : Array.from({ length: colCount }, (_, i) => `col_${i + 1}`);

  return (
    <div className="overflow-hidden rounded-lg border border-[#102821]/12 bg-white">
      {(title || rowCount !== undefined) && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#102821]/8 bg-[#F7FAF8] px-3 py-1.5 text-[11px]">
          <span className="font-semibold text-[#144435]">{title || '查询结果'}</span>
          <span className="text-[#536863] tabular-nums">
            {lowerBound ? '至少 ' : ''}{rowCount ?? rows.length} 行
            {rowCount !== undefined && rowCount > rows.length ? `（仅展示前 ${rows.length} 行）` : ''}
          </span>
        </div>
      )}
      {rows.length === 0 ? (
        <div className="break-words px-3 py-4 text-center text-xs text-[#536863]">
          返回 0 行{cols.length > 0 && `，${cols.length} 列（${cols.join('、')}）`}
        </div>
      ) : (
        <div className="custom-scroll max-h-52 overflow-auto">
          <table className="w-full border-collapse text-left font-mono text-xs tabular-nums">
            <thead className="sticky top-0 z-10 bg-[#EDF5F0] text-[#144435]">
              <tr>
                {cols.map((h, i) => (
                  <th key={i} className="whitespace-nowrap border-b border-[#102821]/10 px-3 py-1.5 font-semibold">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-[#102821]/6">
              {rows.map((r, ri) => (
                <tr key={ri} className="hover:bg-[#F8FAF9]">
                  {cols.map((_, ci) => (
                    <td key={ci} className="whitespace-nowrap px-3 py-1.5 text-[#13221F]">
                      {renderCell(r[ci])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
