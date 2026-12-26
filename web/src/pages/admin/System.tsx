import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { BellRingIcon, PlusIcon, RefreshCwIcon, Trash2Icon } from 'lucide-react'
import { toast } from 'sonner'
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from '@/components/ui/card'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Field, FieldDescription, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Switch } from '@/components/ui/switch'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Combobox } from '@/components/ui/combobox'
import { Spinner } from '@/components/ui/spinner'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet'
import { CodeBlock, CodeBlockContent } from '@/components/ui/code-block'
import { useAuth } from '@/context/auth'
import { apiFetch } from '@/lib/api'
import { formatDateTime } from '@/lib/format'
import { WallpaperSettingsSheet } from '@/components/layout/WallpaperSettingsSheet'
import { InstanceSettingsPanel } from '@/pages/admin/InstanceSettings'
import type { ModelSyncStatusDTO } from '@/types'

interface WebhookDTO {
  id: string
  name: string
  channel: string
  enabled: boolean
  events: string[]
  last_triggered_at: string | null
}

interface AuditDTO {
  id: number
  action: string
  target_type: string
  target_id: string
  client_ip: string
  created_at: string | null
}

export function AdminSystemPage() {
  const { user } = useAuth()
  const isRoot = user?.role === 'root'
  const [searchParams, setSearchParams] = useSearchParams()
  const tab = searchParams.get('tab') || 'general'
  const [settings, setSettings] = useState<Record<string, unknown>>({})
  const [runtime, setRuntime] = useState<Record<string, unknown>>({})
  const [webhooks, setWebhooks] = useState<WebhookDTO[]>([])
  const [audits, setAudits] = useState<AuditDTO[]>([])
  const [syncStatus, setSyncStatus] = useState<ModelSyncStatusDTO | null>(null)
  const [syncingModels, setSyncingModels] = useState(false)

  const [hookOpen, setHookOpen] = useState(false)
  const [hookForm, setHookForm] = useState({ name: '', channel: 'feishu', url: '', secret: '', telegram_chat_id: '' })

  const load = async () => {
    const [sRes, aRes, auRes, mRes] = await Promise.all([
      apiFetch<{ settings: Record<string, unknown>; runtime: Record<string, unknown> }>('/api/system/settings'),
      apiFetch<{ webhooks: WebhookDTO[] }>('/api/alerts'),
      apiFetch<{ items: AuditDTO[] }>('/api/system/audit-logs'),
      apiFetch<{ sync: ModelSyncStatusDTO }>('/api/admin/models/catalog'),
    ])
    setSettings(sRes.settings)
    setRuntime(sRes.runtime)
    setWebhooks(aRes.webhooks)
    setAudits(auRes.items)
    setSyncStatus(mRes.sync)
  }

  useEffect(() => {
    void load()
  }, [])

  const syncModelsNow = async () => {
    setSyncingModels(true)
    try {
      const res = await apiFetch<{
        added: number
        removed: number
        total_models: number
        sync: ModelSyncStatusDTO
      }>('/api/admin/routes/sync?force=true', { method: 'POST' })
      setSyncStatus(res.sync)
      toast.success(`同步完成：在线 ${res.total_models} 个（新增 ${res.added}，清理 ${res.removed}）`)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '拉取失败')
    } finally {
      setSyncingModels(false)
    }
  }

  const saveSettings = async () => {
    try {
      await apiFetch('/api/system/settings', { method: 'PUT', body: JSON.stringify(settings) })
      toast.success('系统设置已保存')
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '保存失败')
    }
  }

  const createHook = async (e: React.FormEvent) => {
    e.preventDefault()
    try {
      await apiFetch('/api/alerts', { method: 'POST', body: JSON.stringify(hookForm) })
      toast.success('告警 Webhook 已添加')
      setHookOpen(false)
      setHookForm({ name: '', channel: 'feishu', url: '', secret: '', telegram_chat_id: '' })
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '添加失败')
    }
  }

  const testHook = async (id: string) => {
    try {
      const res = await apiFetch<{ ok: boolean; detail: string }>(`/api/alerts/${id}/test`, { method: 'POST' })
      if (res.ok) toast.success(`发送成功 (${res.detail})`)
      else toast.error(`发送失败 (${res.detail})`)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '测试失败')
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">系统设置</h1>
        <p className="text-sm text-muted-foreground">站点安全策略、Webhook 告警通道与运行诊断审计日志</p>
      </div>

      <Tabs
        value={tab}
        onValueChange={(value) => setSearchParams(value === 'general' ? {} : { tab: value })}
        className="flex flex-col gap-4"
      >
        <TabsList className="flex h-auto flex-wrap">
          <TabsTrigger value="general">站点与安全</TabsTrigger>
          <TabsTrigger value="wallpaper">登录壁纸</TabsTrigger>
          <TabsTrigger value="instances">多实例连接</TabsTrigger>
          <TabsTrigger value="alerts">告警 Webhook ({webhooks.length})</TabsTrigger>
          <TabsTrigger value="audit">审计与诊断</TabsTrigger>
        </TabsList>

        <TabsContent value="instances">
          <InstanceSettingsPanel />
        </TabsContent>

        <TabsContent value="general" className="flex flex-col gap-4">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">全局策略</CardTitle>
              <CardDescription>修改后立即生效，部分选项仅 Root 可保存。</CardDescription>
            </CardHeader>
            <CardContent>
              <FieldGroup>
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field>
                    <FieldLabel>站点名称</FieldLabel>
                    <Input
                      value={String(settings.site_name ?? '')}
                      onChange={(e) => setSettings((p) => ({ ...p, site_name: e.target.value }))}
                    />
                  </Field>
                  <Field>
                    <FieldLabel>全局并发上限 (0=不限)</FieldLabel>
                    <Input
                      type="number"
                      value={Number(settings.global_concurrency_limit ?? 0)}
                      onChange={(e) => setSettings((p) => ({ ...p, global_concurrency_limit: Number(e.target.value || 0) }))}
                    />
                  </Field>
                </div>
                <Field orientation="horizontal" className="items-center justify-between rounded-lg border p-3">
                  <div>
                    <FieldLabel>开放新用户注册</FieldLabel>
                    <FieldDescription>关闭后仅管理员可创建账号。</FieldDescription>
                  </div>
                  <Switch
                    checked={Boolean(settings.allow_registration)}
                    onCheckedChange={(v) => setSettings((p) => ({ ...p, allow_registration: v }))}
                  />
                </Field>
                <Field orientation="horizontal" className="items-center justify-between rounded-lg border p-3">
                  <div>
                    <FieldLabel>允许上传插件包自动调用 uv 安装 PyPI 依赖</FieldLabel>
                    <FieldDescription>关闭后仅允许依赖已预装环境的零外依插件。</FieldDescription>
                  </div>
                  <Switch
                    checked={Boolean(settings.allow_uv_install)}
                    onCheckedChange={(v) => setSettings((p) => ({ ...p, allow_uv_install: v }))}
                  />
                </Field>
                <Field orientation="horizontal" className="items-center justify-between rounded-lg border p-3">
                  <div>
                    <FieldLabel>公开暴露 Prometheus /metrics 端点</FieldLabel>
                    <FieldDescription>关闭时需 Admin 会话才可抓取指标。</FieldDescription>
                  </div>
                  <Switch
                    checked={Boolean(settings.metrics_public)}
                    onCheckedChange={(v) => setSettings((p) => ({ ...p, metrics_public: v }))}
                  />
                </Field>
              </FieldGroup>
            </CardContent>
            {isRoot && (
              <CardFooter className="border-t pt-4">
                <Button onClick={() => void saveSettings()}>保存设置</Button>
              </CardFooter>
            )}
          </Card>

          <Card>
            <CardHeader className="flex flex-wrap flex-row items-center justify-between gap-2">
              <div>
                <CardTitle className="text-base">插件模型热载入与定时同步</CardTitle>
                <CardDescription>
                  插件模型不设写死默认值，通过已授权上游账号动态热载入并按计划自动刷新。
                </CardDescription>
              </div>
              <Button
                variant="outline"
                size="sm"
                disabled={syncingModels}
                onClick={() => void syncModelsNow()}
              >
                {syncingModels ? (
                  <Spinner data-icon="inline-start" />
                ) : (
                  <RefreshCwIcon data-icon="inline-start" />
                )}
                {syncingModels ? '同步中...' : '立即拉取最新模型'}
              </Button>
            </CardHeader>
            <CardContent className="flex flex-col gap-4">
              <div className="grid gap-3 rounded-lg border bg-muted/30 p-3 text-xs sm:grid-cols-3">
                <div className="flex flex-col gap-0.5">
                  <span className="text-muted-foreground">当前热载入模型数</span>
                  <span className="font-mono font-medium tabular-nums">
                    {syncStatus?.total_models ?? 0} 个
                  </span>
                </div>
                <div className="flex flex-col gap-0.5">
                  <span className="text-muted-foreground">最近同步时间</span>
                  <span className="tabular-nums">
                    {formatDateTime(syncStatus?.last_sync_at)}
                  </span>
                </div>
                <div className="flex flex-col gap-0.5">
                  <span className="text-muted-foreground">下次计划同步</span>
                  <span className="tabular-nums">
                    {syncStatus?.enabled ? formatDateTime(syncStatus?.next_sync_at) : '已停用'}
                  </span>
                </div>
              </div>
              <FieldGroup>
                <Field orientation="horizontal" className="items-center justify-between rounded-lg border p-3">
                  <div>
                    <FieldLabel>启用定时自动拉取插件最新模型列表</FieldLabel>
                    <FieldDescription>内核定时调度器将按设定间隔刷新全部活跃插件的模型目录。</FieldDescription>
                  </div>
                  <Switch
                    checked={Boolean(settings.model_sync_enabled ?? true)}
                    onCheckedChange={(v) => setSettings((p) => ({ ...p, model_sync_enabled: v }))}
                  />
                </Field>
                <Field>
                  <FieldLabel htmlFor="sys-sync-interval">定时拉取间隔（分钟）</FieldLabel>
                  <Input
                    id="sys-sync-interval"
                    type="number"
                    min={1}
                    max={1440}
                    value={Number(settings.model_sync_interval_minutes ?? 30)}
                    onChange={(e) =>
                      setSettings((p) => ({
                        ...p,
                        model_sync_interval_minutes: Math.max(
                          1,
                          Math.min(1440, Number(e.target.value || 30)),
                        ),
                      }))
                    }
                    className="w-40 tabular-nums"
                  />
                  <FieldDescription>可选范围：1 到 1440 分钟（保存后立即重排定时任务）。</FieldDescription>
                </Field>
                <Field orientation="horizontal" className="items-center justify-between rounded-lg border p-3">
                  <div>
                    <FieldLabel>启动或插件热加载时自动同步模型</FieldLabel>
                    <FieldDescription>网关启动、插件启用/重载/上传以及账号变更时立即拉取。</FieldDescription>
                  </div>
                  <Switch
                    checked={Boolean(settings.model_sync_on_startup ?? true)}
                    onCheckedChange={(v) => setSettings((p) => ({ ...p, model_sync_on_startup: v }))}
                  />
                </Field>
                <Field orientation="horizontal" className="items-center justify-between rounded-lg border p-3">
                  <div>
                    <FieldLabel>同步时自动清理上游已下线的自动同步路由</FieldLabel>
                    <FieldDescription>仅清理自动同步且无手动别名的路由，避免路由表残留过期模型。</FieldDescription>
                  </div>
                  <Switch
                    checked={Boolean(settings.model_sync_prune_stale ?? true)}
                    onCheckedChange={(v) => setSettings((p) => ({ ...p, model_sync_prune_stale: v }))}
                  />
                </Field>
              </FieldGroup>
            </CardContent>
            {isRoot && (
              <CardFooter className="border-t pt-4">
                <Button onClick={() => void saveSettings()}>保存同步与全局策略</Button>
              </CardFooter>
            )}
          </Card>
        </TabsContent>

        <TabsContent value="wallpaper">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">登录壁纸</CardTitle>
              <CardDescription>配置登录页与初始化页壁纸，保存后立即生效。</CardDescription>
            </CardHeader>
            <CardContent>
              <WallpaperSettingsSheet embedded />
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="alerts">
          <Card>
            <CardHeader className="flex flex-row items-center justify-between">
              <div>
                <CardTitle className="text-base">异常告警 Webhook</CardTitle>
                <CardDescription>支持飞书、企业微信、Telegram 与通用 HMAC 签名 Webhook。</CardDescription>
              </div>
              <Button size="sm" onClick={() => setHookOpen(true)}>
                <PlusIcon data-icon="inline-start" />
                新增通道
              </Button>
            </CardHeader>
            <CardContent>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>名称</TableHead>
                    <TableHead>通道</TableHead>
                    <TableHead>状态</TableHead>
                    <TableHead>最近触发</TableHead>
                    <TableHead className="text-right">操作</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {webhooks.map((w) => (
                    <TableRow key={w.id}>
                      <TableCell className="font-medium">{w.name}</TableCell>
                      <TableCell><Badge variant="outline">{w.channel}</Badge></TableCell>
                      <TableCell><Badge variant={w.enabled ? 'secondary' : 'outline'}>{w.enabled ? '启用' : '停用'}</Badge></TableCell>
                      <TableCell className="text-xs text-muted-foreground tabular-nums">{formatDateTime(w.last_triggered_at)}</TableCell>
                      <TableCell className="text-right">
                        <div className="flex items-center justify-end gap-1">
                          <Button variant="outline" size="sm" onClick={() => void testHook(w.id)}>
                            <BellRingIcon data-icon="inline-start" />
                            测试
                          </Button>
                          <Button
                            variant="ghost"
                            size="icon-sm"
                            onClick={async () => {
                              await apiFetch(`/api/alerts/${w.id}`, { method: 'DELETE' })
                              await load()
                            }}
                          >
                            <Trash2Icon />
                          </Button>
                        </div>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="audit" className="flex flex-col gap-4">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">运行时诊断</CardTitle>
            </CardHeader>
            <CardContent>
              <CodeBlock size="sm">
                <CodeBlockContent wrap className="max-h-56">{JSON.stringify(runtime, null, 2)}</CodeBlockContent>
              </CodeBlock>
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle className="text-base">管理员操作审计</CardTitle>
            </CardHeader>
            <CardContent>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>时间</TableHead>
                    <TableHead>动作</TableHead>
                    <TableHead>目标</TableHead>
                    <TableHead>IP</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {audits.map((a) => (
                    <TableRow key={a.id}>
                      <TableCell className="text-xs text-muted-foreground tabular-nums">{formatDateTime(a.created_at)}</TableCell>
                      <TableCell className="font-mono text-xs">{a.action}</TableCell>
                      <TableCell className="font-mono text-xs">{a.target_type}:{a.target_id}</TableCell>
                      <TableCell className="font-mono text-xs text-muted-foreground">{a.client_ip}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>

      <Sheet open={hookOpen} onOpenChange={setHookOpen}>
        <SheetContent className="flex flex-col">
          <SheetHeader>
            <SheetTitle>添加告警 Webhook</SheetTitle>
            <SheetDescription>URL 与签名密钥将加密存储。</SheetDescription>
          </SheetHeader>
          <form onSubmit={createHook} className="flex min-h-0 flex-1 flex-col">
            <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
              <FieldGroup>
                <Field>
                  <FieldLabel>名称</FieldLabel>
                  <Input value={hookForm.name} onChange={(e) => setHookForm((p) => ({ ...p, name: e.target.value }))} required />
                </Field>
                <Field>
                  <FieldLabel>通道类型</FieldLabel>
                  <Combobox
                    value={hookForm.channel}
                    searchable={false}
                    onValueChange={(v) => setHookForm((p) => ({ ...p, channel: v }))}
                    options={[
                      { value: 'feishu', label: '飞书机器人' },
                      { value: 'wecom', label: '企业微信' },
                      { value: 'telegram', label: 'Telegram Bot' },
                      { value: 'generic', label: '通用 Webhook (HMAC)' },
                    ]}
                  />
                </Field>
                <Field>
                  <FieldLabel>Webhook URL</FieldLabel>
                  <Input value={hookForm.url} onChange={(e) => setHookForm((p) => ({ ...p, url: e.target.value }))} required placeholder="https://..." />
                </Field>
                <Field>
                  <FieldLabel>签名密钥（可选）</FieldLabel>
                  <Input type="password" value={hookForm.secret} onChange={(e) => setHookForm((p) => ({ ...p, secret: e.target.value }))} />
                </Field>
                {hookForm.channel === 'telegram' && (
                  <Field>
                    <FieldLabel>Telegram Chat ID</FieldLabel>
                    <Input value={hookForm.telegram_chat_id} onChange={(e) => setHookForm((p) => ({ ...p, telegram_chat_id: e.target.value }))} />
                  </Field>
                )}
              </FieldGroup>
            </div>
            <SheetFooter className="flex-row justify-end gap-2 border-t pt-3">
              <Button type="button" variant="outline" onClick={() => setHookOpen(false)}>取消</Button>
              <Button type="submit">保存</Button>
            </SheetFooter>
          </form>
        </SheetContent>
      </Sheet>
    </div>
  )
}
