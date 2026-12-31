/** Keep short waits visible, rounding up only for display. */
export function transferWait(hours: number | null): string {
  if (hours === null || !Number.isFinite(hours)) return '等待复测';
  if (hours <= 0) return '已开放';
  if (hours < 1 / 60) return '不足 1 分钟';
  const minutes = Math.ceil(Math.round(hours * 3_600_000_000) / 60_000_000);
  const whole = Math.floor(minutes / 60);
  const part = minutes % 60;
  if (!whole) return `${part} 分钟`;
  return part ? `${whole} 小时 ${part} 分钟` : `${whole} 小时`;
}
