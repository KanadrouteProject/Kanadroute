export { cn } from 'cn'

export function formatUsd(micro: number | null | undefined): string {
  const val = (micro ?? 0) / 1_000_000
  return `$${val.toLocaleString('en-US', { minimumFractionDigits: val < 0.01 && val > 0 ? 4 : 2, maximumFractionDigits: 4 })}`
}

export function formatNumber(n: number | null | undefined): string {
  if (n === null || n === undefined) return '—'
  return n.toLocaleString('en-US')
}

export function formatCompact(n: number | null | undefined): string {
  const v = n ?? 0
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(2)}M`
  if (v >= 1_000) return `${(v / 1_000).toFixed(1)}K`
  return String(v)
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString('zh-CN', { hour12: false })
}
