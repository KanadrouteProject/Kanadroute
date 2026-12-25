import { useEffect, useState } from 'react'
import { PlusIcon, RefreshCwIcon, Settings2Icon, Trash2Icon } from 'lucide-react'
import { toast } from 'sonner'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet'
import { Field, FieldDescription, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Switch } from '@/components/ui/switch'
import { Spinner } from '@/components/ui/spinner'
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import { apiFetch } from '@/lib/api'
import { formatDateTime } from '@/lib/format'
import type { ModelSyncStatusDTO } from '@/types'

interface RouteDTO {
  id: string
  public_model_id: string
  plugin_id: string
  upstream_model_id: string
  region: string
  priority: number
  weight: number
  enabled: boolean
  is_free_model: boolean
}

interface FallbackDTO {
  id: string
  source_model: string
  fallback_models: string[]
  enabled: boolean
  trigger_on_status: string[]
}

export function AdminRoutingPage() {
  const [routes, setRoutes] = useState<RouteDTO[]>([])
  const [chains, setChains] = useState<FallbackDTO[]>([])
  const [syncStatus, setSyncStatus] = useState<ModelSyncStatusDTO | null>(null)
  const [syncing, setSyncing] = useState(false)

  const [syncOpen, setSyncOpen] = useState(false)
  const [savingSync, setSavingSync] = useState(false)
  const [syncForm, setSyncForm] = useState({
    enabled: true,
    interval_minutes: 30,
    on_startup: true,
    prune_stale: true,
  })

  const [chainOpen, setChainOpen] = useState(false)
  const [sourceModel, setSourceModel] = useState('')
  const [fallbackList, setFallbackList] = useState('')

  const load = async () => {
    const [rRes, cRes] = await Promise.all([
      apiFetch<{ routes: RouteDTO[]; sync?: ModelSyncStatusDTO }>('/api/admin/routes'),
      apiFetch<{ chains: FallbackDTO[] }>('/api/admin/fallback-chains'),
    ])
    setRoutes(rRes.routes)
    setChains(cRes.chains)
    if (rRes.sync) {
      setSyncStatus(rRes.sync)
      setSyncForm({
        enabled: rRes.sync.enabled,
        interval_minutes: rRes.sync.interval_minutes,
        on_startup: rRes.sync.on_startup,
        prune_stale: rRes.sync.prune_stale,
      })
    }
  }

  useEffect(() => {
    void load()
  }, [])

  const sync = async () => {
    setSyncing(true)
    try {
      const res = await apiFetch<{
        added: number
        removed?: number
        total_models?: number
        sync?: ModelSyncStatusDTO
      }>('/api/admin/routes/sync?force=true', { method: 'POST' })
      toast.success(
        `同步完成：在线 ${res.total_models ?? 0} 个（新增 ${res.added}，清理 ${res.removed ?? 0}）`,
      )
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '同步失败')
    } finally {
      setSyncing(false)
    }
  }

  const saveSyncConfig = async (e: React.FormEvent) => {
    e.preventDefault()
    setSavingSync(true)
    try {
      const res = await apiFetch<{ sync: ModelSyncStatusDTO }>('/api/admin/models/sync-config', {
        method: 'PUT',
        body: JSON.stringify(syncForm),
      })
      setSyncStatus(res.sync)
      toast.success('模型定时同步配置已保存')
      setSyncOpen(false)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '保存失败')
    } finally {
      setSavingSync(false)
    }
  }

  const delRoute = async (id: string) => {
    await apiFetch(`/api/admin/routes/${id}`, { method: 'DELETE' })
    await load()
  }

  const saveChain = async (e: React.FormEvent) => {
    e.preventDefault()
    try {
      await apiFetch('/api/admin/fallback-chains', {
        method: 'POST',
        body: JSON.stringify({
          source_model: sourceModel.trim(),
          fallback_models: fallbackList.split(',').map((s) => s.trim()).filter(Boolean),
          enabled: true,
          trigger_on_status: ['5xx', '429', 'no_account'],
        }),
      })
      toast.success('降级链已保存')
      setChainOpen(false)
      setSourceModel('')
      setFallbackList('')
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '保存失败')
    }
  }

  const delChain = async (id: string) => {
    await apiFetch(`/api/admin/fallback-chains/${id}`, { method: 'DELETE' })
    await load()
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-col gap-1">
          <h1 className="text-2xl font-semibold tracking-tight">路由与降级</h1>
          <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
            <span>插件模型动态热载入，无写死默认模型。</span>
            {syncStatus && (
              <Badge variant={syncStatus.enabled ? 'secondary' : 'outline'} className="tabular-nums">
                {syncStatus.enabled
                  ? `定时拉取：每 ${syncStatus.interval_minutes} 分钟`
                  : '定时拉取：已停用'}
              </Badge>
            )}
            {syncStatus?.last_sync_at && (
              <span className="text-xs tabular-nums">
                最近同步 {formatDateTime(syncStatus.last_sync_at)}
              </span>
            )}
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" size="sm" onClick={() => setSyncOpen(true)}>
            <Settings2Icon data-icon="inline-start" />
            定时同步设置
          </Button>
          <Button variant="outline" size="sm" disabled={syncing} onClick={() => void sync()}>
            {syncing ? (
              <Spinner data-icon="inline-start" />
            ) : (
              <RefreshCwIcon data-icon="inline-start" />
            )}
            {syncing ? '同步中...' : '立即拉取最新模型'}
          </Button>
          <Button size="sm" onClick={() => setChainOpen(true)}>
            <PlusIcon data-icon="inline-start" />
            新建降级链
          </Button>
        </div>
      </div>

      <Tabs defaultValue="routes" className="flex flex-col gap-4">
        <TabsList>
          <TabsTrigger value="routes">模型路由表 ({routes.length})</TabsTrigger>
          <TabsTrigger value="fallbacks">跨模型降级链 ({chains.length})</TabsTrigger>
        </TabsList>

        <TabsContent value="routes">
          <Card>
            <CardContent className="pt-6">
              {routes.length === 0 ? (
                <Empty>
                  <EmptyHeader>
                    <EmptyTitle>当前暂无热载入路由记录</EmptyTitle>
                    <EmptyDescription>
                      所有插件模型均从已授权的上游账号动态拉取，不含写死默认模型。请添加上游账号后点击「立即拉取最新模型」。
                    </EmptyDescription>
                  </EmptyHeader>
                </Empty>
              ) : (
                <div className="overflow-x-auto">
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>对外模型 ID</TableHead>
                        <TableHead>目标插件</TableHead>
                        <TableHead>上游模型</TableHead>
                        <TableHead className="text-right">优先级 / 权重</TableHead>
                        <TableHead>属性</TableHead>
                        <TableHead className="text-right">操作</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {routes.map((r) => (
                        <TableRow key={r.id}>
                          <TableCell className="font-mono text-xs">{r.public_model_id}</TableCell>
                          <TableCell><Badge variant="outline">{r.plugin_id}</Badge></TableCell>
                          <TableCell className="font-mono text-xs text-muted-foreground">{r.upstream_model_id}</TableCell>
                          <TableCell className="text-right text-xs tabular-nums">{r.priority} / {r.weight}</TableCell>
                          <TableCell>
                            <div className="flex gap-1">
                              {r.is_free_model && <Badge>免费</Badge>}
                              <Badge variant={r.enabled ? 'secondary' : 'outline'}>{r.enabled ? '启用' : '停用'}</Badge>
                            </div>
                          </TableCell>
                          <TableCell className="text-right">
                            <Button variant="ghost" size="icon-sm" onClick={() => void delRoute(r.id)}>
                              <Trash2Icon />
                            </Button>
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </div>
              )}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="fallbacks">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">跨模型降级链</CardTitle>
              <CardDescription>主模型遇到 5xx / 429 / 无可用账号时自动按顺序尝试备用模型。</CardDescription>
            </CardHeader>
            <CardContent>
              {chains.length === 0 ? (
                <Empty>
                  <EmptyHeader>
                    <EmptyTitle>暂未配置降级链</EmptyTitle>
                  </EmptyHeader>
                </Empty>
              ) : (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>主模型</TableHead>
                      <TableHead>降级顺序</TableHead>
                      <TableHead>触发条件</TableHead>
                      <TableHead className="text-right">操作</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {chains.map((c) => (
                      <TableRow key={c.id}>
                        <TableCell className="font-mono text-xs font-medium">{c.source_model}</TableCell>
                        <TableCell>
                          <div className="flex flex-wrap gap-1">
                            {c.fallback_models.map((fm) => (
                              <Badge key={fm} variant="secondary" className="font-mono text-xs">{fm}</Badge>
                            ))}
                          </div>
                        </TableCell>
                        <TableCell>
                          <div className="flex flex-wrap gap-1">
                            {c.trigger_on_status.map((t) => (
                              <Badge key={t} variant="outline" className="text-xs">{t}</Badge>
                            ))}
                          </div>
                        </TableCell>
                        <TableCell className="text-right">
                          <Button variant="ghost" size="icon-sm" onClick={() => void delChain(c.id)}>
                            <Trash2Icon />
                          </Button>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>

      <Sheet open={syncOpen} onOpenChange={setSyncOpen}>
        <SheetContent className="flex flex-col">
          <SheetHeader>
            <SheetTitle>定时模型同步设置</SheetTitle>
            <SheetDescription>配置内核定期从活跃插件动态拉取最新模型列表的策略。</SheetDescription>
          </SheetHeader>
          <form onSubmit={saveSyncConfig} className="flex min-h-0 flex-1 flex-col">
            <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
              <FieldGroup>
                <Field orientation="horizontal" className="items-center justify-between rounded-lg border p-3">
                  <div>
                    <FieldLabel>启用定时自动拉取</FieldLabel>
                    <FieldDescription>关闭后仅在手动点击或账号/插件变更时刷新模型。</FieldDescription>
                  </div>
                  <Switch
                    checked={syncForm.enabled}
                    onCheckedChange={(v) => setSyncForm((p) => ({ ...p, enabled: v }))}
                  />
                </Field>
                <Field>
                  <FieldLabel htmlFor="route-sync-interval">拉取间隔（分钟）</FieldLabel>
                  <Input
                    id="route-sync-interval"
                    type="number"
                    min={1}
                    max={1440}
                    value={syncForm.interval_minutes}
                    onChange={(e) =>
                      setSyncForm((p) => ({
                        ...p,
                        interval_minutes: Math.max(1, Math.min(1440, Number(e.target.value || 30))),
                      }))
                    }
                    className="w-40 tabular-nums"
                  />
                </Field>
                <Field orientation="horizontal" className="items-center justify-between rounded-lg border p-3">
                  <div>
                    <FieldLabel>启动/热载入时自动同步</FieldLabel>
                    <FieldDescription>插件启用、重载、上传时触发实时模型拉取。</FieldDescription>
                  </div>
                  <Switch
                    checked={syncForm.on_startup}
                    onCheckedChange={(v) => setSyncForm((p) => ({ ...p, on_startup: v }))}
                  />
                </Field>
                <Field orientation="horizontal" className="items-center justify-between rounded-lg border p-3">
                  <div>
                    <FieldLabel>清理已下线的自动同步路由</FieldLabel>
                    <FieldDescription>保留手动别名路由，自动清理上游已移除的模型。</FieldDescription>
                  </div>
                  <Switch
                    checked={syncForm.prune_stale}
                    onCheckedChange={(v) => setSyncForm((p) => ({ ...p, prune_stale: v }))}
                  />
                </Field>
              </FieldGroup>
            </div>
            <SheetFooter className="flex-row justify-end gap-2 border-t pt-3">
              <Button type="button" variant="outline" onClick={() => setSyncOpen(false)}>取消</Button>
              <Button type="submit" disabled={savingSync}>
                {savingSync && <Spinner data-icon="inline-start" />}
                保存策略
              </Button>
            </SheetFooter>
          </form>
        </SheetContent>
      </Sheet>

      <Sheet open={chainOpen} onOpenChange={setChainOpen}>
        <SheetContent className="flex flex-col">
          <SheetHeader>
            <SheetTitle>配置跨模型降级链</SheetTitle>
            <SheetDescription>当主模型无可用账号或触发限流/5xx 时自动按序降级。</SheetDescription>
          </SheetHeader>
          <form onSubmit={saveChain} className="flex min-h-0 flex-1 flex-col">
            <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
              <FieldGroup>
                <Field>
                  <FieldLabel>主模型 ID</FieldLabel>
                  <Input value={sourceModel} onChange={(e) => setSourceModel(e.target.value)} required placeholder="cn/deepseek-v4-pro" />
                </Field>
                <Field>
                  <FieldLabel>备用模型列表（逗号分隔）</FieldLabel>
                  <Input value={fallbackList} onChange={(e) => setFallbackList(e.target.value)} required placeholder="cn/qwen3.8-max, cn/deepseek-v4.1-flash" />
                </Field>
              </FieldGroup>
            </div>
            <SheetFooter className="flex-row justify-end gap-2 border-t pt-3">
              <Button type="button" variant="outline" onClick={() => setChainOpen(false)}>取消</Button>
              <Button type="submit">保存降级链</Button>
            </SheetFooter>
          </form>
        </SheetContent>
      </Sheet>
    </div>
  )
}
