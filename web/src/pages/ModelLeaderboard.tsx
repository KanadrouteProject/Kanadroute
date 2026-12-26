import { useEffect, useMemo, useState } from 'react'
import { RefreshCwIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import { Progress } from '@/components/ui/progress'
import { Skeleton } from '@/components/ui/skeleton'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { ModelIcon } from '@/components/models/ModelIcon'
import { apiFetch } from '@/lib/api'
import { formatCompact, formatNumber } from '@/lib/format'

type SortKey = 'requests' | 'tokens' | 'credits' | 'cache'
type HoursKey = '24' | '168' | '720' | '0'

interface LeaderboardItem {
  rank: number
  model: string
  plugin_id: string | null
  requests: number
  successes: number
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
  cached_tokens: number
  cache_creation_tokens: number
  credits: number
  icon_url?: string | null
}

interface LeaderboardResponse {
  hours: number
  sort: SortKey
  totals: {
    requests: number
    total_tokens: number
    cached_tokens: number
    cache_creation_tokens: number
    credits: number
  }
  items: LeaderboardItem[]
}

const SORT_VALUE: Record<SortKey, (item: LeaderboardItem) => number> = {
  requests: (item) => item.requests,
  tokens: (item) => item.total_tokens,
  credits: (item) => item.credits,
  cache: (item) => item.cached_tokens,
}

export function ModelLeaderboardPage() {
  const [hours, setHours] = useState<HoursKey>('168')
  const [sort, setSort] = useState<SortKey>('requests')
  const [data, setData] = useState<LeaderboardResponse | null>(null)
  const [loading, setLoading] = useState(true)

  const load = async () => {
    setLoading(true)
    try {
      const res = await apiFetch<LeaderboardResponse>(
        `/api/models/leaderboard?hours=${hours}&sort=${sort}&limit=50`,
      )
      setData(res)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '加载排行榜失败')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
  }, [hours, sort])

  const maxMetric = useMemo(() => {
    if (!data?.items.length) return 1
    return Math.max(...data.items.map((item) => SORT_VALUE[sort](item)), 1)
  }, [data, sort])

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-col gap-1">
          <h1 className="text-2xl font-semibold tracking-tight">模型使用排行榜</h1>
          <p className="text-sm text-muted-foreground">
            按请求日志汇总使用量、Credits、Tokens 与缓存读取。
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={() => void load()}>
          <RefreshCwIcon data-icon="inline-start" />
          刷新
        </Button>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <ToggleGroup
          type="single"
          value={hours}
          onValueChange={(v) => v && setHours(v as HoursKey)}
          variant="outline"
          size="sm"
        >
          <ToggleGroupItem value="24">24 小时</ToggleGroupItem>
          <ToggleGroupItem value="168">7 天</ToggleGroupItem>
          <ToggleGroupItem value="720">30 天</ToggleGroupItem>
          <ToggleGroupItem value="0">全部</ToggleGroupItem>
        </ToggleGroup>
        <ToggleGroup
          type="single"
          value={sort}
          onValueChange={(v) => v && setSort(v as SortKey)}
          variant="outline"
          size="sm"
        >
          <ToggleGroupItem value="requests">使用量</ToggleGroupItem>
          <ToggleGroupItem value="tokens">Tokens</ToggleGroupItem>
          <ToggleGroupItem value="credits">Credits</ToggleGroupItem>
          <ToggleGroupItem value="cache">缓存读取</ToggleGroupItem>
        </ToggleGroup>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <SummaryCard label="使用量" value={data?.totals.requests} loading={loading} />
        <SummaryCard label="Tokens" value={data?.totals.total_tokens} loading={loading} compact />
        <SummaryCard label="Credits" value={data?.totals.credits} loading={loading} digits />
        <SummaryCard label="缓存读取" value={data?.totals.cached_tokens} loading={loading} compact />
      </div>

      <Card>
        <CardHeader>
          <CardTitle>排行明细</CardTitle>
          <CardDescription>同一模型的多次调用会合并统计，大众模型会显示远端图标。</CardDescription>
        </CardHeader>
        <CardContent>
          {loading ? (
            <div className="flex flex-col gap-3">
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
            </div>
          ) : !data?.items.length ? (
            <Empty>
              <EmptyHeader>
                <EmptyTitle>暂无使用记录</EmptyTitle>
                <EmptyDescription>发起模型调用后，这里会按使用量、Credits、Tokens 和缓存读取排出名次。</EmptyDescription>
              </EmptyHeader>
            </Empty>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="w-14">排名</TableHead>
                  <TableHead>模型</TableHead>
                  <TableHead className="text-right">使用量</TableHead>
                  <TableHead className="text-right">Tokens</TableHead>
                  <TableHead className="text-right">Credits</TableHead>
                  <TableHead className="text-right">缓存读取</TableHead>
                  <TableHead className="hidden w-40 md:table-cell">占比</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.items.map((item) => {
                  const metric = SORT_VALUE[sort](item)
                  return (
                    <TableRow key={item.model}>
                      <TableCell className="tabular-nums text-muted-foreground">{item.rank}</TableCell>
                      <TableCell>
                        <div className="flex min-w-0 items-center gap-2">
                          <ModelIcon model={item.model} iconUrl={item.icon_url} size="sm" />
                          <div className="min-w-0">
                            <div className="truncate font-medium">{item.model}</div>
                            {item.plugin_id && (
                              <div className="truncate text-xs text-muted-foreground">{item.plugin_id}</div>
                            )}
                          </div>
                        </div>
                      </TableCell>
                      <TableCell className="text-right tabular-nums">{formatNumber(item.requests)}</TableCell>
                      <TableCell className="text-right tabular-nums">{formatCompact(item.total_tokens)}</TableCell>
                      <TableCell className="text-right tabular-nums">{item.credits.toLocaleString('zh-CN', { maximumFractionDigits: 4 })}</TableCell>
                      <TableCell className="text-right tabular-nums">{formatCompact(item.cached_tokens)}</TableCell>
                      <TableCell className="hidden md:table-cell">
                        <div className="flex items-center gap-2">
                          <Progress value={(metric / maxMetric) * 100} />
                          <span className="w-10 text-right text-xs tabular-nums text-muted-foreground">
                            {Math.round((metric / maxMetric) * 100)}%
                          </span>
                        </div>
                      </TableCell>
                    </TableRow>
                  )
                })}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </div>
  )
}

function SummaryCard({
  label,
  value,
  loading,
  compact,
  digits,
}: {
  label: string
  value?: number
  loading: boolean
  compact?: boolean
  digits?: boolean
}) {
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardDescription>{label}</CardDescription>
        <CardTitle className="text-2xl tabular-nums">
          {loading ? (
            <Skeleton className="h-8 w-20" />
          ) : digits ? (
            (value ?? 0).toLocaleString('zh-CN', { maximumFractionDigits: 4 })
          ) : compact ? (
            formatCompact(value)
          ) : (
            formatNumber(value)
          )}
        </CardTitle>
      </CardHeader>
    </Card>
  )
}
