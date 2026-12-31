import { useEffect, useState } from 'react'
import { RefreshCwIcon } from 'lucide-react'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Combobox } from '@/components/ui/combobox'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { Empty, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import { CodeBlock, CodeBlockContent, CodeBlockHeader, CodeBlockTitle } from '@/components/ui/code-block'
import { LoadingOverlay } from '@/components/common/LoadingOverlay'
import { SmoothHeightBox } from '@/components/layout/SmoothHeightBox'
import { useAuth } from '@/context/auth'
import { useHashTab } from '@/hooks/use-hash-tab'
import { apiFetch } from '@/lib/api'
import { formatDateTime, formatUsd } from '@/lib/format'
import {
  PLUGIN_ACTION_OPTIONS,
  PLUGIN_LEVEL_OPTIONS,
  pluginActionLabel,
  pluginLevelBadge,
} from '@/lib/plugin-logs'
import { cn } from '@/lib/utils'
import type { PluginLogDTO, PluginLogSummaryDTO, RequestLogDTO } from '@/types'

export function LogsPage() {
  const { user } = useAuth()
  const isAdmin = user?.role === 'admin' || user?.role === 'root'
  const [activeTab, setActiveTab] = useHashTab(
    isAdmin ? (['requests', 'plugins'] as const) : (['requests'] as const),
    'requests',
  )

  // Request logs state
  const [items, setItems] = useState<RequestLogDTO[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [protocol, setProtocol] = useState('all')
  const [status, setStatus] = useState('all')
  const [reqPlugin, setReqPlugin] = useState('all')
  const [model, setModel] = useState('')
  const [reqLoading, setReqLoading] = useState(false)
  const [selected, setSelected] = useState<RequestLogDTO | null>(null)

  // Plugin behavior logs state
  const [plItems, setPlItems] = useState<PluginLogDTO[]>([])
  const [plTotal, setPlTotal] = useState(0)
  const [plPage, setPlPage] = useState(1)
  const [plSummary, setPlSummary] = useState<PluginLogSummaryDTO[]>([])
  const [plPlugin, setPlPlugin] = useState('all')
  const [plAction, setPlAction] = useState('all')
  const [plLevel, setPlLevel] = useState('all')
  const [plSearch, setPlSearch] = useState('')
  const [plLoading, setPlLoading] = useState(false)
  const [selectedPlLog, setSelectedPlLog] = useState<PluginLogDTO | null>(null)

  const loadReqLogs = async (p = page) => {
    setReqLoading(true)
    try {
      const q = new URLSearchParams({ page: String(p), page_size: '30' })
      if (protocol !== 'all') q.set('protocol', protocol)
      if (status !== 'all') q.set('status', status)
      if (reqPlugin !== 'all') q.set('plugin_id', reqPlugin)
      if (model.trim()) q.set('model', model.trim())
      const res = await apiFetch<{ total: number; items: RequestLogDTO[] }>(`/api/logs?${q.toString()}`)
      setItems(res.items)
      setTotal(res.total)
    } finally {
      setReqLoading(false)
    }
  }

  const loadPluginLogs = async (p = plPage) => {
    if (!isAdmin) return
    setPlLoading(true)
    try {
      const q = new URLSearchParams({ page: String(p), page_size: '30' })
      if (plPlugin !== 'all') q.set('plugin_id', plPlugin)
      if (plAction !== 'all') q.set('action', plAction)
      if (plLevel !== 'all') q.set('level', plLevel)
      if (plSearch.trim()) q.set('search', plSearch.trim())
      const res = await apiFetch<{
        total: number
        plugins: PluginLogSummaryDTO[]
        items: PluginLogDTO[]
      }>(`/api/plugins/logs?${q.toString()}`)
      setPlItems(res.items)
      setPlTotal(res.total)
      setPlSummary(res.plugins)
    } finally {
      setPlLoading(false)
    }
  }

  useEffect(() => {
    void loadReqLogs(page)
  }, [page, protocol, status, reqPlugin])

  useEffect(() => {
    if (isAdmin) {
      void loadPluginLogs(plPage)
    }
  }, [isAdmin, plPage, plPlugin, plAction, plLevel])

  const allPluginCount = plSummary.reduce((acc, s) => acc + s.total, 0)
  const pluginFilterOptions = [
    { value: 'all', label: '全部插件' },
    ...plSummary.map((s) => ({
      value: s.plugin_id,
      label: s.plugin_id,
      description: `${s.total} 条日志${s.errors > 0 ? ` · ${s.errors} 错误` : ''}`,
    })),
  ]

  const reqLogSection = (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <Input
          className="w-56"
          placeholder="筛选模型名称..."
          value={model}
          onChange={(e) => setModel(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && void loadReqLogs(1)}
        />
        {isAdmin && plSummary.length > 0 && (
          <Combobox
            value={reqPlugin}
            onValueChange={(v) => { setReqPlugin(v); setPage(1) }}
            className="w-44"
            placeholder="全部插件"
            searchPlaceholder="搜索插件..."
            options={pluginFilterOptions}
          />
        )}
        <Combobox
          value={protocol}
          searchable={false}
          onValueChange={(v) => { setProtocol(v); setPage(1) }}
          className="w-40"
          options={[
            { value: 'all', label: '全部协议' },
            { value: 'openai_chat', label: 'OpenAI Chat' },
            { value: 'openai_responses', label: 'Responses' },
            { value: 'anthropic', label: 'Anthropic' },
          ]}
        />
        <Combobox
          value={status}
          searchable={false}
          onValueChange={(v) => { setStatus(v); setPage(1) }}
          className="w-32"
          options={[
            { value: 'all', label: '全部状态' },
            { value: 'ok', label: '成功' },
            { value: 'error', label: '错误' },
          ]}
        />
        <Button variant="outline" size="sm" onClick={() => void loadReqLogs(1)} className="ml-auto">
          <RefreshCwIcon data-icon="inline-start" />
          刷新
        </Button>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">请求明细</CardTitle>
        </CardHeader>
        <CardContent>
          <SmoothHeightBox clipPadding={false}>
            <LoadingOverlay loading={reqLoading} hasData={items.length > 0}>
              {items.length === 0 ? (
                <Empty>
                  <EmptyHeader>
                    <EmptyTitle>暂无消费日志记录</EmptyTitle>
                  </EmptyHeader>
                </Empty>
              ) : (
                <div className="overflow-x-auto">
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>时间</TableHead>
                        <TableHead>插件 / 模型</TableHead>
                        <TableHead>协议</TableHead>
                        <TableHead className="text-right">首字 / 总耗时</TableHead>
                        <TableHead className="text-right">Tokens (读/写缓存)</TableHead>
                        <TableHead className="text-right">费用</TableHead>
                        <TableHead className="text-right">状态</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {items.map((r) => (
                        <TableRow key={r.id} className="cursor-pointer" onClick={() => setSelected(r)}>
                          <TableCell className="text-xs text-muted-foreground tabular-nums">
                            {formatDateTime(r.created_at)}
                          </TableCell>
                          <TableCell>
                            <div className="flex items-center gap-2">
                              <Badge variant="outline">{r.plugin_id || '—'}</Badge>
                              <span className="max-w-48 truncate font-mono text-xs">{r.public_model}</span>
                            </div>
                          </TableCell>
                          <TableCell className="text-xs">{r.protocol}</TableCell>
                          <TableCell className="text-right text-xs tabular-nums">
                            {r.ttft_ms != null ? `${r.ttft_ms}ms` : '—'} / {r.total_ms}ms
                          </TableCell>
                          <TableCell className="text-right text-xs tabular-nums">
                            {r.prompt_tokens + r.completion_tokens}
                            {r.cached_tokens > 0 && <span className="text-muted-foreground"> (读 {r.cached_tokens})</span>}
                            {(r.cache_creation_tokens ?? 0) > 0 && (
                              <span className="text-muted-foreground"> (写 {r.cache_creation_tokens})</span>
                            )}
                          </TableCell>
                          <TableCell className="text-right text-xs tabular-nums">{formatUsd(r.cost_micro)}</TableCell>
                          <TableCell className="text-right">
                            <Badge variant={r.status_code < 400 ? 'secondary' : 'destructive'}>{r.status_code}</Badge>
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </div>
              )}
            </LoadingOverlay>
          </SmoothHeightBox>
          <div className="mt-4 flex items-center justify-between text-xs text-muted-foreground">
            <span className="tabular-nums">第 {page} 页 · 共 {total} 条</span>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>上一页</Button>
              <Button variant="outline" size="sm" disabled={page * 30 >= total} onClick={() => setPage((p) => p + 1)}>下一页</Button>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  )

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-1">
        <h1 className="text-2xl font-semibold tracking-tight">日志中心</h1>
        <p className="text-sm text-muted-foreground">
          {isAdmin
            ? '统一查看模型消费请求明细与分插件生命周期/任务/告警行为日志'
            : `共 ${total} 条请求记录，点击任意行查看拆解详情`}
        </p>
      </div>

      {isAdmin ? (
        <Tabs value={activeTab} onValueChange={setActiveTab} className="flex flex-col gap-4">
          <TabsList>
            <TabsTrigger value="requests">消费请求日志 ({total})</TabsTrigger>
            <TabsTrigger value="plugins">插件行为日志 ({allPluginCount})</TabsTrigger>
          </TabsList>

          <TabsContent value="requests">{reqLogSection}</TabsContent>

          <TabsContent value="plugins" className="flex flex-col gap-4">
            {/* Per-plugin switcher strip */}
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-5">
              <button
                type="button"
                onClick={() => { setPlPlugin('all'); setPlPage(1) }}
                className={cn(
                  'flex flex-col gap-1 rounded-xl border bg-card p-3 text-left transition-colors hover:border-primary/40',
                  plPlugin === 'all' ? 'border-primary bg-accent/40' : 'border-border',
                )}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium">全部插件</span>
                  <Badge variant="secondary" className="tabular-nums">{allPluginCount}</Badge>
                </div>
                <span className="text-xs text-muted-foreground">汇总视图</span>
              </button>

              {plSummary.map((s) => (
                <button
                  key={s.plugin_id}
                  type="button"
                  onClick={() => { setPlPlugin(s.plugin_id); setPlPage(1) }}
                  className={cn(
                    'flex flex-col gap-1 rounded-xl border bg-card p-3 text-left transition-colors hover:border-primary/40',
                    plPlugin === s.plugin_id ? 'border-primary bg-accent/40' : 'border-border',
                  )}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate font-mono text-sm font-medium">{s.plugin_id}</span>
                    <div className="flex items-center gap-1">
                      {s.errors > 0 && (
                        <Badge variant="destructive" className="tabular-nums">{s.errors}</Badge>
                      )}
                      <Badge variant="outline" className="tabular-nums">{s.total}</Badge>
                    </div>
                  </div>
                  <span className="truncate text-xs text-muted-foreground tabular-nums">
                    {formatDateTime(s.last_at)}
                  </span>
                </button>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <Input
                className="w-56"
                placeholder="搜索行为消息..."
                value={plSearch}
                onChange={(e) => setPlSearch(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && void loadPluginLogs(1)}
              />
              <Combobox
                value={plPlugin}
                onValueChange={(v) => { setPlPlugin(v); setPlPage(1) }}
                className="w-44"
                placeholder="全部插件"
                searchPlaceholder="搜索插件..."
                options={pluginFilterOptions}
              />
              <Combobox
                value={plAction}
                onValueChange={(v) => { setPlAction(v); setPlPage(1) }}
                className="w-40"
                placeholder="全部行为"
                searchPlaceholder="搜索行为..."
                options={PLUGIN_ACTION_OPTIONS}
              />
              <Combobox
                value={plLevel}
                searchable={false}
                onValueChange={(v) => { setPlLevel(v); setPlPage(1) }}
                className="w-36"
                options={PLUGIN_LEVEL_OPTIONS}
              />
              <Button variant="outline" size="sm" onClick={() => void loadPluginLogs(1)} className="ml-auto">
                <RefreshCwIcon data-icon="inline-start" />
                刷新
              </Button>
            </div>

            <Card>
              <CardHeader>
                <CardTitle className="text-base">
                  {plPlugin === 'all' ? '全部插件行为明细' : `${plPlugin} 行为明细`}
                </CardTitle>
              </CardHeader>
              <CardContent>
                <SmoothHeightBox clipPadding={false}>
                  <LoadingOverlay loading={plLoading} hasData={plItems.length > 0}>
                    {plItems.length === 0 ? (
                      <Empty>
                        <EmptyHeader>
                          <EmptyTitle>暂无匹配的插件行为日志</EmptyTitle>
                        </EmptyHeader>
                      </Empty>
                    ) : (
                      <div className="overflow-x-auto">
                        <Table>
                          <TableHeader>
                            <TableRow>
                              <TableHead>时间</TableHead>
                              <TableHead>插件</TableHead>
                              <TableHead>行为</TableHead>
                              <TableHead>级别</TableHead>
                              <TableHead>消息</TableHead>
                            </TableRow>
                          </TableHeader>
                          <TableBody>
                            {plItems.map((log) => {
                              const lv = pluginLevelBadge(log.level)
                              return (
                                <TableRow
                                  key={log.id}
                                  className="cursor-pointer"
                                  onClick={() => setSelectedPlLog(log)}
                                >
                                  <TableCell className="whitespace-nowrap text-xs text-muted-foreground tabular-nums">
                                    {formatDateTime(log.created_at)}
                                  </TableCell>
                                  <TableCell>
                                    <Badge variant="outline" className="font-mono text-xs">
                                      {log.plugin_id}
                                    </Badge>
                                  </TableCell>
                                  <TableCell className="whitespace-nowrap">
                                    <Badge variant="secondary">{pluginActionLabel(log.action)}</Badge>
                                  </TableCell>
                                  <TableCell>
                                    <Badge variant={lv.variant}>{lv.label}</Badge>
                                  </TableCell>
                                  <TableCell className="max-w-md truncate text-xs">
                                    {log.message}
                                  </TableCell>
                                </TableRow>
                              )
                            })}
                          </TableBody>
                        </Table>
                      </div>
                    )}
                  </LoadingOverlay>
                </SmoothHeightBox>
                <div className="mt-4 flex items-center justify-between text-xs text-muted-foreground">
                  <span className="tabular-nums">第 {plPage} 页 · 共 {plTotal} 条</span>
                  <div className="flex gap-2">
                    <Button variant="outline" size="sm" disabled={plPage <= 1} onClick={() => setPlPage((p) => p - 1)}>上一页</Button>
                    <Button variant="outline" size="sm" disabled={plPage * 30 >= plTotal} onClick={() => setPlPage((p) => p + 1)}>下一页</Button>
                  </div>
                </div>
              </CardContent>
            </Card>
          </TabsContent>
        </Tabs>
      ) : (
        reqLogSection
      )}

      {/* Request log detail Sheet */}
      <Sheet open={selected !== null} onOpenChange={(v) => !v && setSelected(null)}>
        <SheetContent size="xl" className="flex flex-col">
          <SheetHeader>
            <SheetTitle>请求详情</SheetTitle>
            <SheetDescription className="font-mono text-xs">{selected?.request_id}</SheetDescription>
          </SheetHeader>
          {selected && (
            <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-4 py-4 text-sm">
              {[
                ['时间', formatDateTime(selected.created_at)],
                ['协议', selected.protocol],
                ['插件', selected.plugin_id || '—'],
                ['公开模型', selected.public_model],
                ['上游模型', selected.upstream_model],
                ['状态码', String(selected.status_code)],
                ['首字延迟 (TTFT)', selected.ttft_ms != null ? `${selected.ttft_ms} ms` : '—'],
                ['总耗时', `${selected.total_ms} ms`],
                ['生成速度 (TPS)', selected.tps != null ? `${selected.tps} t/s` : '—'],
                ['输入 Tokens', String(selected.prompt_tokens)],
                ['缓存读取 Tokens', String(selected.cached_tokens)],
                ['缓存写入 Tokens', String(selected.cache_creation_tokens ?? 0)],
                ['输出 Tokens', String(selected.completion_tokens)],
                ['推理 Tokens', String(selected.reasoning_tokens)],
                ['扣费 (USD)', formatUsd(selected.cost_micro)],
                ['官方参考价 (RMB)', `¥${selected.official_cost_rmb}`],
                ['上游 Credits', selected.upstream_credits != null ? String(selected.upstream_credits) : '—'],
                ['客户端 IP', selected.client_ip || '—'],
                ['错误', selected.error_message || '无'],
              ].map(([k, v]) => (
                <div key={k} className="flex items-center justify-between gap-4 border-b pb-1.5">
                  <span className="text-muted-foreground">{k}</span>
                  <span className="truncate font-mono text-xs tabular-nums">{v}</span>
                </div>
              ))}
            </div>
          )}
        </SheetContent>
      </Sheet>

      {/* Plugin behavior log detail Sheet */}
      <Sheet open={selectedPlLog !== null} onOpenChange={(v) => !v && setSelectedPlLog(null)}>
        <SheetContent size="xl" className="flex flex-col">
          <SheetHeader>
            <SheetTitle>插件行为日志详情</SheetTitle>
            <SheetDescription className="font-mono text-xs">
              {selectedPlLog?.plugin_id} · {selectedPlLog?.action}
            </SheetDescription>
          </SheetHeader>
          {selectedPlLog && (
            <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 py-4 text-sm">
              <div className="flex flex-col gap-2">
                {[
                  ['记录时间', formatDateTime(selectedPlLog.created_at)],
                  ['插件 ID', selectedPlLog.plugin_id],
                  ['行为类型', pluginActionLabel(selectedPlLog.action)],
                  ['日志级别', pluginLevelBadge(selectedPlLog.level).label],
                  ['执行状态', selectedPlLog.status === 'ok' ? '成功' : '失败'],
                  ['关联账号', selectedPlLog.account_id || '—'],
                ].map(([k, v]) => (
                  <div key={k} className="flex items-center justify-between gap-4 border-b pb-1.5">
                    <span className="text-muted-foreground">{k}</span>
                    <span className="truncate font-mono text-xs tabular-nums">{v}</span>
                  </div>
                ))}
              </div>
              <div className="flex flex-col gap-1.5">
                <span className="text-xs font-medium text-muted-foreground">消息内容</span>
                <p className="rounded-lg border bg-muted/40 p-3 text-xs leading-relaxed">
                  {selectedPlLog.message}
                </p>
              </div>
              <CodeBlock size="sm">
                <CodeBlockHeader>
                  <CodeBlockTitle>结构化详情 (已脱敏)</CodeBlockTitle>
                </CodeBlockHeader>
                <CodeBlockContent wrap className="max-h-72">
                  {JSON.stringify(selectedPlLog.detail || {}, null, 2)}
                </CodeBlockContent>
              </CodeBlock>
            </div>
          )}
        </SheetContent>
      </Sheet>
    </div>
  )
}
