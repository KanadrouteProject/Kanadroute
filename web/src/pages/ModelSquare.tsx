import { useEffect, useState } from 'react'
import { CopyIcon, RefreshCwIcon, SearchIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@/components/ui/input-group'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { ModelIcon } from '@/components/models/ModelIcon'
import { apiFetch } from '@/lib/api'
import { copyText } from '@/lib/clipboard'
import { formatCompact } from '@/lib/format'
import type { ModelItem } from '@/types'

export function ModelSquarePage() {
  const [models, setModels] = useState<ModelItem[]>([])
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState('all')
  const [multiplier, setMultiplier] = useState(1.0)
  const [syncError, setSyncError] = useState<string | null>(null)

  const load = async (refresh = false) => {
    try {
      const res = await apiFetch<{
        models: ModelItem[]
        group_multiplier: number
        sync?: {
          per_plugin?: Record<string, { status?: string; error?: string | null; count?: number }>
        }
      }>(`/api/models${refresh ? '?refresh=true' : ''}`)
      setModels(res.models)
      setMultiplier(res.group_multiplier)
      const failures = Object.entries(res.sync?.per_plugin ?? {})
        .filter(([, info]) => info.status === 'error' || (res.models.length === 0 && info.status === 'no_account'))
        .map(([pid, info]) =>
          info.status === 'no_account'
            ? `${pid}: 没有可用账号，无法同步模型目录`
            : `${pid}: ${info.error || '模型目录同步失败'}`,
        )
      setSyncError(failures.length > 0 ? failures.join('；') : null)
    } catch (err) {
      const message = err instanceof Error ? err.message : '加载模型失败'
      setSyncError(message)
      toast.error(message)
    }
  }

  useEffect(() => {
    void load(false)
  }, [])

  const filtered = models.filter((m) => {
    if (filter === 'free' && !m.is_free_model) return false
    if (filter === 'reasoning' && !m.supports_reasoning) return false
    if (filter === 'vision' && !m.supports_vision) return false
    if (search.trim()) {
      const q = search.trim().toLowerCase()
      return (
        m.id.toLowerCase().includes(q) ||
        m.display_name.toLowerCase().includes(q) ||
        m.plugin_id.toLowerCase().includes(q)
      )
    }
    return true
  })

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-col gap-1">
          <h1 className="text-2xl font-semibold tracking-tight">模型广场</h1>
          <p className="text-sm text-muted-foreground tabular-nums">
            当前分组计费倍率: ×{multiplier} · 共 {models.length} 个可用模型
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={() => void load(true)}>
          <RefreshCwIcon data-icon="inline-start" />
          刷新目录
        </Button>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <InputGroup className="w-72">
          <InputGroupAddon>
            <SearchIcon />
          </InputGroupAddon>
          <InputGroupInput
            placeholder="搜索模型 ID 或插件..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </InputGroup>
        <ToggleGroup
          type="single"
          value={filter}
          onValueChange={(v) => v && setFilter(v)}
          variant="outline"
          size="sm"
        >
          <ToggleGroupItem value="all">全部</ToggleGroupItem>
          <ToggleGroupItem value="free">免费</ToggleGroupItem>
          <ToggleGroupItem value="reasoning">推理</ToggleGroupItem>
          <ToggleGroupItem value="vision">视觉</ToggleGroupItem>
        </ToggleGroup>
      </div>

      {syncError && (
        <Alert variant="destructive">
          <AlertTitle>模型目录同步失败</AlertTitle>
          <AlertDescription>{syncError}</AlertDescription>
        </Alert>
      )}

      {filtered.length === 0 ? (
        <Empty>
          <EmptyHeader>
            <EmptyTitle>{syncError ? '模型目录未能载入' : '暂无匹配模型'}</EmptyTitle>
            <EmptyDescription>
              {syncError
                ? '请根据上方失败原因检查账号授权、上游连通性或插件状态后重试。'
                : '插件模型均通过上游账号动态热载入，无写死默认模型。请添加可用账号后在「路由与降级」或「分组列表」中同步。'}
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {filtered.map((m) => (
            <Card key={`${m.plugin_id}:${m.id}`} className="flex flex-col">
              <CardHeader className="pb-2">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex min-w-0 items-start gap-2">
                    <ModelIcon model={m.id} iconUrl={m.icon_url} />
                    <div className="min-w-0">
                      <CardTitle className="truncate text-base">{m.display_name || m.id}</CardTitle>
                      <CardDescription className="truncate font-mono text-xs">{m.id}</CardDescription>
                    </div>
                  </div>
                  <Badge variant="outline">{m.plugin_id}</Badge>
                </div>
              </CardHeader>
              <CardContent className="flex flex-1 flex-col gap-3">
                {m.description && (
                  <p className="line-clamp-2 text-xs text-muted-foreground">{m.description}</p>
                )}
                <div className="flex flex-wrap gap-1.5">
                  {m.is_free_model && <Badge>免费</Badge>}
                  {m.supports_reasoning && <Badge variant="secondary">推理</Badge>}
                  {m.supports_vision && <Badge variant="secondary">视觉</Badge>}
                  {m.supports_tools && <Badge variant="secondary">工具</Badge>}
                  {m.region !== 'default' && <Badge variant="outline">{m.region.toUpperCase()}</Badge>}
                  {(m.credit_multiplier ?? m.price_factor) != null && (
                    <Badge variant="outline">积分 ×{m.credit_multiplier ?? m.price_factor}</Badge>
                  )}
                </div>
                <div className="flex items-center justify-between text-xs text-muted-foreground tabular-nums">
                  <span>上下文 {m.context_window ? formatCompact(m.context_window) : '—'}</span>
                  <span>输出 {m.max_output_tokens ? formatCompact(m.max_output_tokens) : '—'}</span>
                </div>
              </CardContent>
              <CardFooter className="border-t pt-3">
                <Button
                  variant="outline"
                  size="sm"
                  className="w-full"
                  onClick={async () => {
                    const ok = await copyText(m.id)
                    if (ok) toast.success(`已复制模型 ID: ${m.id}`)
                    else toast.error('复制失败，请手动复制')
                  }}
                >
                  <CopyIcon data-icon="inline-start" />
                  复制模型 ID
                </Button>
              </CardFooter>
            </Card>
          ))}
        </div>
      )}
    </div>
  )
}
