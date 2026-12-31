import { useEffect, useState } from 'react'
import {
  Area,
  AreaChart,
  CartesianGrid,
  XAxis,
  YAxis,
} from 'recharts'
import {
  ActivityIcon,
  CoinsIcon,
  GaugeIcon,
  PlugZapIcon,
  RefreshCwIcon,
} from 'lucide-react'
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import {
  ChartContainer,
  ChartTooltip,
  ChartTooltipContent,
  type ChartConfig,
} from '@/components/ui/chart'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Skeleton } from '@/components/ui/skeleton'
import { AnimatedNumber } from '@/components/ui/animated-number'
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import {
  CodeBlock,
  CodeBlockActions,
  CodeBlockContent,
  CodeBlockCopyButton,
  CodeBlockHeader,
  CodeBlockTitle,
} from '@/components/ui/code-block'
import { ModelIcon } from '@/components/models/ModelIcon'
import { apiFetch } from '@/lib/api'
import { formatCompact, formatUsd } from '@/lib/format'
import { useAuth } from '@/context/auth'

interface OverviewData {
  kpis: {
    requests: number
    success_rate: number
    total_tokens: number
    cache_hit_rate: number
    cost_micro: number
    official_cost_rmb: number
    avg_ttft_ms: number | null
    avg_tps: number | null
    total_accounts: number
    healthy_accounts: number
    active_plugins: number
  }
  trend: Array<{ time: string; requests: number; tokens: number; cost_usd: number; errors: number }>
  models: Array<{
    model: string
    requests: number
    tokens: number
    cost_micro: number
    official_rmb: number
    icon_url?: string | null
  }>
}

const CHART_CONFIG = {
  requests: { label: '请求数', color: 'var(--chart-1)' },
  tokens: { label: 'Tokens', color: 'var(--chart-2)' },
} satisfies ChartConfig

export function DashboardPage() {
  const { user } = useAuth()
  const [hours, setHours] = useState('24')
  const [data, setData] = useState<OverviewData | null>(null)
  const [loading, setLoading] = useState(true)

  const load = async (h = hours) => {
    setLoading(true)
    try {
      const res = await apiFetch<OverviewData>(`/api/dashboard/overview?hours=${h}`)
      setData(res)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load(hours)
  }, [hours])

  const origin = typeof window !== 'undefined' ? window.location.origin : 'http://127.0.0.1:8000'
  const openaiSnippet = `from openai import OpenAI\n\nclient = OpenAI(base_url="${origin}/v1", api_key="sk-kr-YOUR_KEY")\nresp = client.chat.completions.create(\n    model="cn/deepseek-v4.1-flash",\n    messages=[{"role": "user", "content": "Hello Kanadroute!"}],\n)\nprint(resp.choices[0].message.content)`
  const responsesSnippet = `curl ${origin}/v1/responses \\\n  -H "Authorization: Bearer sk-kr-YOUR_KEY" \\\n  -H "Content-Type: application/json" \\\n  -d '{"model":"cn/deepseek-v4.1-flash","input":"Hello Responses API"}'`
  const claudeSnippet = `export ANTHROPIC_BASE_URL="${origin}"\nexport ANTHROPIC_AUTH_TOKEN="sk-kr-YOUR_KEY"\nclaude`

  const isAdmin = user?.role === 'admin' || user?.role === 'root'

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-col gap-1">
          <h1 className="text-2xl font-semibold tracking-tight">概览仪表盘</h1>
          <p className="text-sm text-muted-foreground">
            统一观测所有协议入口、插件健康度与配额消耗
          </p>
        </div>
        <div className="flex items-center gap-2">
          <ToggleGroup
            type="single"
            value={hours}
            onValueChange={(v) => v && setHours(v)}
            variant="outline"
            size="sm"
          >
            <ToggleGroupItem value="24">24H</ToggleGroupItem>
            <ToggleGroupItem value="168">7D</ToggleGroupItem>
            <ToggleGroupItem value="720">30D</ToggleGroupItem>
          </ToggleGroup>
          <Button variant="outline" size="sm" onClick={() => void load(hours)}>
            <RefreshCwIcon data-icon="inline-start" />
            刷新
          </Button>
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="app-interactive-card">
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground">请求总量</CardTitle>
            <ActivityIcon className="text-muted-foreground" />
          </CardHeader>
          <CardContent className="flex flex-col gap-1">
            {loading ? (
              <Skeleton className="h-8 w-24" />
            ) : (
              <AnimatedNumber
                value={data?.kpis.requests ?? 0}
                className="text-2xl font-semibold tabular-nums"
              />
            )}
            <span className="text-xs text-muted-foreground tabular-nums">
              成功率 {data?.kpis.success_rate ?? 100}%
            </span>
          </CardContent>
        </Card>

        <Card className="app-interactive-card">
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground">消耗额度 / 余额</CardTitle>
            <CoinsIcon className="text-muted-foreground" />
          </CardHeader>
          <CardContent className="flex flex-col gap-1">
            {loading ? (
              <Skeleton className="h-8 w-28" />
            ) : (
              <AnimatedNumber
                value={data?.kpis.cost_micro ?? 0}
                format={(n) => formatUsd(n)}
                className="text-2xl font-semibold tabular-nums"
              />
            )}
            <span className="text-xs text-muted-foreground tabular-nums">
              账户余额 {formatUsd(user?.quota_micro)}
            </span>
          </CardContent>
        </Card>

        <Card className="app-interactive-card">
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground">Token 与缓存命中</CardTitle>
            <GaugeIcon className="text-muted-foreground" />
          </CardHeader>
          <CardContent className="flex flex-col gap-1">
            {loading ? (
              <Skeleton className="h-8 w-24" />
            ) : (
              <AnimatedNumber
                value={data?.kpis.total_tokens ?? 0}
                format={(n) => formatCompact(n)}
                className="text-2xl font-semibold tabular-nums"
              />
            )}
            <span className="text-xs text-muted-foreground tabular-nums">
              缓存命中 {data?.kpis.cache_hit_rate ?? 0}% · TTFT {data?.kpis.avg_ttft_ms ?? '—'}ms
            </span>
          </CardContent>
        </Card>

        <Card className="app-interactive-card">
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground">
              {isAdmin ? '插件与账号池健康' : '平均生成速度'}
            </CardTitle>
            <PlugZapIcon className="text-muted-foreground" />
          </CardHeader>
          <CardContent className="flex flex-col gap-1">
            {loading ? (
              <Skeleton className="h-8 w-20" />
            ) : isAdmin ? (
              <span className="text-2xl font-semibold tabular-nums">
                <AnimatedNumber value={data?.kpis.healthy_accounts ?? 0} /> / {data?.kpis.total_accounts ?? 0}
              </span>
            ) : data?.kpis.avg_tps ? (
              <AnimatedNumber
                value={data.kpis.avg_tps}
                format={(n) => `${n.toFixed(1)} t/s`}
                className="text-2xl font-semibold tabular-nums"
              />
            ) : (
              <span className="text-2xl font-semibold tabular-nums">—</span>
            )}
            <span className="text-xs text-muted-foreground tabular-nums">
              {isAdmin
                ? `${data?.kpis.active_plugins ?? 0} 个启用插件`
                : `官方参考价 ¥${data?.kpis.official_cost_rmb ?? 0}`}
            </span>
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>调用趋势</CardTitle>
            <CardDescription>按小时聚合的请求数量变化</CardDescription>
          </CardHeader>
          <CardContent>
            {!data?.trend?.length ? (
              <Empty>
                <EmptyHeader>
                  <EmptyTitle>暂无调用数据</EmptyTitle>
                  <EmptyDescription>在「聊天测试」或使用 API 令牌发起请求后将在此显示趋势。</EmptyDescription>
                </EmptyHeader>
              </Empty>
            ) : (
              <ChartContainer config={CHART_CONFIG} className="h-64 w-full">
                <AreaChart data={data.trend}>
                  <CartesianGrid vertical={false} />
                  <XAxis dataKey="time" tickLine={false} axisLine={false} tickMargin={8} />
                  <YAxis tickLine={false} axisLine={false} width={36} />
                  <ChartTooltip content={<ChartTooltipContent />} />
                  <Area
                    type="monotone"
                    dataKey="requests"
                    stroke="var(--color-requests)"
                    fill="var(--color-requests)"
                    fillOpacity={0.18}
                    strokeWidth={2}
                  />
                </AreaChart>
              </ChartContainer>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>热门模型排行</CardTitle>
            <CardDescription>当前时间窗口消耗最多的模型</CardDescription>
          </CardHeader>
          <CardContent>
            {!data?.models?.length ? (
              <Empty>
                <EmptyHeader>
                  <EmptyTitle>暂无排行数据</EmptyTitle>
                </EmptyHeader>
              </Empty>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>模型</TableHead>
                    <TableHead className="text-right">请求</TableHead>
                    <TableHead className="text-right">Tokens</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {data.models.slice(0, 6).map((m) => (
                    <TableRow key={m.model}>
                      <TableCell>
                        <div className="flex min-w-0 items-center gap-2">
                          <ModelIcon model={m.model} iconUrl={m.icon_url} size="sm" />
                          <span className="max-w-36 truncate font-mono text-xs">{m.model}</span>
                        </div>
                      </TableCell>
                      <TableCell className="text-right tabular-nums">{m.requests}</TableCell>
                      <TableCell className="text-right tabular-nums text-muted-foreground">
                        {formatCompact(m.tokens)}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <div className="flex items-center justify-between gap-2">
            <div>
              <CardTitle>30 秒极速接入</CardTitle>
              <CardDescription>所有插件自动兼容 OpenAI Chat、OpenAI Responses 与 Anthropic Messages 三大协议</CardDescription>
            </div>
            <Badge variant="secondary">统一入口 /v1</Badge>
          </div>
        </CardHeader>
        <CardContent>
          <Tabs defaultValue="openai" className="flex flex-col gap-3">
            <TabsList>
              <TabsTrigger value="openai">OpenAI Chat SDK</TabsTrigger>
              <TabsTrigger value="responses">OpenAI Responses</TabsTrigger>
              <TabsTrigger value="anthropic">Claude Code / Anthropic</TabsTrigger>
            </TabsList>
            <TabsContent value="openai">
              <CodeBlock>
                <CodeBlockHeader>
                  <CodeBlockTitle>Python (OpenAI SDK)</CodeBlockTitle>
                  <CodeBlockActions>
                    <CodeBlockCopyButton value={openaiSnippet} />
                  </CodeBlockActions>
                </CodeBlockHeader>
                <CodeBlockContent wrap>{openaiSnippet}</CodeBlockContent>
              </CodeBlock>
            </TabsContent>
            <TabsContent value="responses">
              <CodeBlock>
                <CodeBlockHeader>
                  <CodeBlockTitle>cURL (/v1/responses)</CodeBlockTitle>
                  <CodeBlockActions>
                    <CodeBlockCopyButton value={responsesSnippet} />
                  </CodeBlockActions>
                </CodeBlockHeader>
                <CodeBlockContent wrap>{responsesSnippet}</CodeBlockContent>
              </CodeBlock>
            </TabsContent>
            <TabsContent value="anthropic">
              <CodeBlock>
                <CodeBlockHeader>
                  <CodeBlockTitle>Claude Code 环境变量</CodeBlockTitle>
                  <CodeBlockActions>
                    <CodeBlockCopyButton value={claudeSnippet} />
                  </CodeBlockActions>
                </CodeBlockHeader>
                <CodeBlockContent wrap>{claudeSnippet}</CodeBlockContent>
              </CodeBlock>
            </TabsContent>
          </Tabs>
        </CardContent>
      </Card>
    </div>
  )
}
