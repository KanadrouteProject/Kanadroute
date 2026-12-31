import { useEffect, useRef, useState } from 'react'
import {
  BookOpenIcon,
  DownloadIcon,
  ExternalLinkIcon,
  PlusIcon,
  RefreshCwIcon,
  RotateCcwIcon,
  ScrollTextIcon,
  SettingsIcon,
  Trash2Icon,
  UploadIcon,
} from 'lucide-react'
import { toast } from 'sonner'
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Switch } from '@/components/ui/switch'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Field, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Combobox } from '@/components/ui/combobox'
import { Spinner } from '@/components/ui/spinner'
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import { CodeBlock, CodeBlockContent, CodeBlockHeader, CodeBlockTitle } from '@/components/ui/code-block'
import { MarkdownView } from '@/components/plugins/MarkdownView'
import { PluginGlyph } from '@/components/plugins/PluginGlyph'
import { SchemaFormRenderer } from '@/components/plugins/SchemaFormRenderer'
import { useAuth } from '@/context/auth'
import { usePluginNav } from '@/context/plugin-nav'
import { apiFetch } from '@/lib/api'
import { formatDateTime } from '@/lib/format'
import {
  PLUGIN_ACTION_OPTIONS,
  PLUGIN_LEVEL_OPTIONS,
  pluginActionLabel,
  pluginLevelBadge,
} from '@/lib/plugin-logs'
import type { PluginDTO, PluginLogDTO } from '@/types'

interface RegistrySource {
  id: string
  name: string
  index_url: string
  enabled: boolean
  last_synced_at: string | null
  last_error: string | null
}

interface MarketplaceItem {
  id: string
  name: string
  version: string
  description?: string
  author?: string
  source_id: string
  source_name: string
  installed_version: string | null
  install_state: 'available' | 'installed' | 'update_available'
}

type BusyAction = 'toggle-enable' | 'toggle-disable' | 'reload' | 'rollback' | 'install-deps' | null

const PLUGIN_STATUS_LABELS: Record<string, string> = {
  active: '运行中',
  disabled: '已停用',
  error: '异常',
  unloaded: '未加载',
  deps_missing: '待安装依赖',
}

export function AdminPluginsPage() {
  const { user } = useAuth()
  const { refreshPluginNav } = usePluginNav()
  const isRoot = user?.role === 'root'
  const [plugins, setPlugins] = useState<PluginDTO[]>([])
  const [sources, setSources] = useState<RegistrySource[]>([])
  const [marketplace, setMarketplace] = useState<MarketplaceItem[]>([])
  const [busyActions, setBusyActions] = useState<Record<string, BusyAction>>({})

  const [uploadOpen, setUploadOpen] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [preflightLog, setPreflightLog] = useState('')
  const [dragActive, setDragActive] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)

  const [cfgPlugin, setCfgPlugin] = useState<PluginDTO | null>(null)
  const [cfgValues, setCfgValues] = useState<Record<string, unknown>>({})
  const [savingCfg, setSavingCfg] = useState(false)

  const [logPlugin, setLogPlugin] = useState<PluginDTO | null>(null)
  const [pluginLogs, setPluginLogs] = useState<PluginLogDTO[]>([])
  const [loadingLogs, setLoadingLogs] = useState(false)
  const [logAction, setLogAction] = useState('all')
  const [logLevel, setLogLevel] = useState('all')

  const [uninstallTarget, setUninstallTarget] = useState<PluginDTO | null>(null)
  const [readmePlugin, setReadmePlugin] = useState<PluginDTO | null>(null)
  const [readmeMarkdown, setReadmeMarkdown] = useState('')
  const [readmeLoading, setReadmeLoading] = useState(false)
  const [regOpen, setRegOpen] = useState(false)
  const [regName, setRegName] = useState('')
  const [regUrl, setRegUrl] = useState('')

  const setBusy = (pluginId: string, action: BusyAction) => {
    setBusyActions((prev) => ({ ...prev, [pluginId]: action }))
  }

  const load = async () => {
    const [pRes, rRes] = await Promise.all([
      apiFetch<{ plugins: PluginDTO[] }>('/api/plugins'),
      apiFetch<{ sources: RegistrySource[]; marketplace: MarketplaceItem[] }>('/api/plugins/registries'),
    ])
    setPlugins(pRes.plugins)
    setSources(rRes.sources)
    setMarketplace(rRes.marketplace)
    void refreshPluginNav()
  }

  const loadLogsFor = async (pluginId: string, act = logAction, lv = logLevel) => {
    setLoadingLogs(true)
    try {
      const q = new URLSearchParams({ page: '1', page_size: '50' })
      if (act !== 'all') q.set('action', act)
      if (lv !== 'all') q.set('level', lv)
      const res = await apiFetch<{ items: PluginLogDTO[] }>(
        `/api/plugins/${pluginId}/logs?${q.toString()}`,
      )
      setPluginLogs(res.items)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '加载插件日志失败')
    } finally {
      setLoadingLogs(false)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  useEffect(() => {
    if (logPlugin) {
      void loadLogsFor(logPlugin.id, logAction, logLevel)
    }
  }, [logPlugin, logAction, logLevel])

  const uploadZip = async (file: File) => {
    setUploading(true)
    setPreflightLog('')
    try {
      const fd = new FormData()
      fd.append('file', file)
      const res = await apiFetch<{ id: string; version: string; preflight_log: string; restart_required: boolean }>(
        '/api/plugins/upload',
        { method: 'POST', body: fd },
      )
      setPreflightLog(res.preflight_log || '安装成功')
      toast.success(
        res.restart_required
          ? `已安装 ${res.id} v${res.version}（检测到原生扩展，需重启生效）`
          : `插件 ${res.id} v${res.version} 已热加载生效`,
      )
      await load()
    } catch (err) {
      const msg = err instanceof Error ? err.message : '上传安装失败'
      setPreflightLog(msg)
      toast.error(msg)
    } finally {
      setUploading(false)
    }
  }

  const openConfig = async (p: PluginDTO) => {
    setCfgPlugin(p)
    const res = await apiFetch<{ config: Record<string, unknown> }>(`/api/plugins/${p.id}/config`)
    setCfgValues(res.config || {})
  }

  const openLogs = (p: PluginDTO) => {
    setLogAction('all')
    setLogLevel('all')
    setPluginLogs([])
    setLogPlugin(p)
  }

  const saveConfig = async () => {
    if (!cfgPlugin) return
    setSavingCfg(true)
    try {
      await apiFetch(`/api/plugins/${cfgPlugin.id}/config`, {
        method: 'PUT',
        body: JSON.stringify({ config: cfgValues }),
      })
      toast.success('插件配置已热更新')
      setCfgPlugin(null)
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '保存失败')
    } finally {
      setSavingCfg(false)
    }
  }

  const togglePlugin = async (p: PluginDTO, next: boolean) => {
    if (busyActions[p.id]) return
    setBusy(p.id, next ? 'toggle-enable' : 'toggle-disable')
    try {
      await apiFetch(`/api/plugins/${p.id}/${next ? 'enable' : 'disable'}`, { method: 'POST' })
      toast.success(next ? `已启用 ${p.name}` : `已禁用 ${p.name}`)
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '操作失败')
    } finally {
      setBusy(p.id, null)
    }
  }

  const reloadPlugin = async (p: PluginDTO) => {
    if (busyActions[p.id]) return
    setBusy(p.id, 'reload')
    try {
      await apiFetch(`/api/plugins/${p.id}/reload`, { method: 'POST' })
      toast.success(`已热重载 ${p.name}`)
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '重载失败')
    } finally {
      setBusy(p.id, null)
    }
  }

  const installPluginDeps = async (p: PluginDTO) => {
    if (busyActions[p.id]) return
    setBusy(p.id, 'install-deps')
    try {
      const res = await apiFetch<{ installed: string[]; loaded: boolean }>(
        `/api/plugins/${p.id}/install-deps`,
        { method: 'POST' },
      )
      toast.success(
        res.installed.length > 0
          ? `已安装 ${p.name} 的依赖：${res.installed.join('、')}`
          : `${p.name} 的依赖已齐全`,
      )
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '安装依赖失败')
    } finally {
      setBusy(p.id, null)
    }
  }

  const openReadme = async (p: PluginDTO) => {
    setReadmePlugin(p)
    setReadmeMarkdown('')
    setReadmeLoading(true)
    try {
      const res = await apiFetch<{ markdown: string }>(`/api/plugins/${p.id}/readme`)
      setReadmeMarkdown(res.markdown)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '加载插件简介失败')
      setReadmePlugin(null)
    } finally {
      setReadmeLoading(false)
    }
  }

  const rollbackPlugin = async (p: PluginDTO) => {
    if (busyActions[p.id]) return
    setBusy(p.id, 'rollback')
    try {
      const res = await apiFetch<{ version: string }>(`/api/plugins/${p.id}/rollback`, { method: 'POST' })
      toast.success(`已回滚 ${p.name} 至 v${res.version}`)
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '回滚失败')
    } finally {
      setBusy(p.id, null)
    }
  }

  const confirmUninstall = async () => {
    if (!uninstallTarget) return
    try {
      await apiFetch(`/api/plugins/${uninstallTarget.id}`, { method: 'DELETE' })
      toast.success(`已卸载插件 ${uninstallTarget.name}`)
      setUninstallTarget(null)
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '卸载失败')
    }
  }

  const addRegistry = async (e: React.FormEvent) => {
    e.preventDefault()
    try {
      await apiFetch('/api/plugins/registries', {
        method: 'POST',
        body: JSON.stringify({ name: regName, index_url: regUrl }),
      })
      toast.success('已添加插件索引源')
      setRegOpen(false)
      setRegName('')
      setRegUrl('')
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '添加失败')
    }
  }

  const syncSource = async (id: string) => {
    try {
      const res = await apiFetch<{ count: number }>(`/api/plugins/registries/${id}/sync`, { method: 'POST' })
      toast.success(`已同步 ${res.count} 个远程插件`)
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '同步失败')
    }
  }

  const installFromMarketplace = async (item: MarketplaceItem) => {
    try {
      await apiFetch(`/api/plugins/registries/${item.source_id}/install/${item.id}`, { method: 'POST' })
      toast.success(`已安装/更新 ${item.name} v${item.version}`)
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '安装失败')
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">插件中心</h1>
          <p className="text-sm text-muted-foreground">即插即用微内核插件管理，支持远程上传 `.zip` 插件包免重启热装与回滚</p>
        </div>
        {isRoot && (
          <Button onClick={() => { setPreflightLog(''); setUploadOpen(true) }}>
            <UploadIcon data-icon="inline-start" />
            上传插件包 (.zip)
          </Button>
        )}
      </div>

      <Tabs defaultValue="installed" className="flex flex-col gap-4">
        <TabsList>
          <TabsTrigger value="installed">已安装插件 ({plugins.length})</TabsTrigger>
          <TabsTrigger value="registry">远程插件仓库 ({marketplace.length})</TabsTrigger>
        </TabsList>

        <TabsContent value="installed">
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {plugins.map((p) => {
              const busy = busyActions[p.id] ?? null
              const isToggling = busy === 'toggle-enable' || busy === 'toggle-disable'
              return (
                <Card key={p.id} className="app-interactive-card flex flex-col">
                  <CardHeader className="pb-2">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <CardTitle className="flex items-center gap-2 text-base">
                          <PluginGlyph
                            iconUrl={p.icon_url}
                            icon={p.icon || (typeof p.manifest?.icon === 'string' ? p.manifest.icon : null)}
                            alt=""
                            className="size-5"
                          />
                          <span className="truncate">{p.name}</span>
                          <Badge variant="outline" className="font-mono text-xs">v{p.version}</Badge>
                        </CardTitle>
                        <CardDescription className="truncate font-mono text-xs">{p.id}</CardDescription>
                      </div>
                      {isRoot && (
                        <div className="flex shrink-0 items-center gap-2">
                          {isToggling && (
                            <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
                              <Spinner className="size-3.5" />
                              {busy === 'toggle-enable' ? '启用中' : '停用中'}
                            </span>
                          )}
                          <Switch
                            checked={p.enabled}
                            disabled={busy !== null}
                            aria-busy={isToggling}
                            onCheckedChange={(v) => void togglePlugin(p, v)}
                          />
                        </div>
                      )}
                    </div>
                  </CardHeader>
                  <CardContent className="flex flex-1 flex-col gap-3">
                    <p className="line-clamp-2 text-xs text-muted-foreground">
                      {String(p.manifest?.description || '—')}
                    </p>
                    {(p.homepage || p.manifest?.homepage) && (
                      <a
                        href={p.homepage || String(p.manifest?.homepage)}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-xs text-primary underline-offset-4 hover:underline"
                      >
                        <ExternalLinkIcon className="size-3.5" />
                        远程仓库
                      </a>
                    )}
                    <div className="flex flex-wrap gap-1.5">
                      <Badge
                        variant={
                          p.needs_deps_install
                            ? 'outline'
                            : p.status === 'active'
                              ? 'secondary'
                              : p.status === 'error'
                                ? 'destructive'
                                : 'outline'
                        }
                      >
                        {p.needs_deps_install
                          ? PLUGIN_STATUS_LABELS.deps_missing
                          : PLUGIN_STATUS_LABELS[p.status] || p.status}
                      </Badge>
                      <Badge variant="outline">{p.source === 'builtin' ? '内置' : '远程上传'}</Badge>
                      <Badge variant="outline" className="tabular-nums">{p.account_count} 账号</Badge>
                      {p.in_flight > 0 && <Badge variant="secondary">{p.in_flight} 在途</Badge>}
                    </div>
                    {p.needs_deps_install && (
                      <Alert>
                        <AlertDescription className="text-xs">
                          缺少依赖：{(p.missing_deps || []).join('、')}
                        </AlertDescription>
                      </Alert>
                    )}
                    {p.error_message && !p.needs_deps_install && (
                      <Alert variant="destructive">
                        <AlertDescription className="text-xs">{p.error_message}</AlertDescription>
                      </Alert>
                    )}
                  </CardContent>
                  <CardFooter className="flex flex-wrap gap-2 border-t pt-3">
                    {p.has_readme && (
                      <Button variant="outline" size="sm" onClick={() => void openReadme(p)}>
                        <BookOpenIcon data-icon="inline-start" />
                        简介
                      </Button>
                    )}
                    {isRoot && p.needs_deps_install && (
                      <Button
                        size="sm"
                        disabled={busy !== null}
                        onClick={() => void installPluginDeps(p)}
                      >
                        {busy === 'install-deps' ? (
                          <Spinner data-icon="inline-start" />
                        ) : (
                          <DownloadIcon data-icon="inline-start" />
                        )}
                        安装依赖
                      </Button>
                    )}
                    <Button variant="outline" size="sm" onClick={() => void openConfig(p)}>
                      <SettingsIcon data-icon="inline-start" />
                      配置
                    </Button>
                    <Button variant="outline" size="sm" onClick={() => openLogs(p)}>
                      <ScrollTextIcon data-icon="inline-start" />
                      日志
                    </Button>
                    {isRoot && (
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={busy !== null}
                        onClick={() => void reloadPlugin(p)}
                      >
                        {busy === 'reload' ? (
                          <Spinner data-icon="inline-start" />
                        ) : (
                          <RefreshCwIcon data-icon="inline-start" />
                        )}
                        重载
                      </Button>
                    )}
                    {isRoot && p.has_rollback && (
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={busy !== null}
                        onClick={() => void rollbackPlugin(p)}
                      >
                        {busy === 'rollback' ? (
                          <Spinner data-icon="inline-start" />
                        ) : (
                          <RotateCcwIcon data-icon="inline-start" />
                        )}
                        回滚
                      </Button>
                    )}
                    {isRoot && p.source === 'uploaded' && (
                      <Button
                        variant="ghost"
                        size="sm"
                        disabled={busy !== null}
                        onClick={() => setUninstallTarget(p)}
                      >
                        <Trash2Icon data-icon="inline-start" />
                        卸载
                      </Button>
                    )}
                  </CardFooter>
                </Card>
              )
            })}
          </div>
        </TabsContent>

        <TabsContent value="registry" className="flex flex-col gap-4">
          <div className="flex items-center justify-between">
            <span className="text-sm text-muted-foreground">配置远程 JSON 清单索引源，经 SHA-256 校验与隔离子进程预检后一键安装</span>
            {isRoot && (
              <Button variant="outline" size="sm" onClick={() => setRegOpen(true)}>
                <PlusIcon data-icon="inline-start" />
                添加索引源
              </Button>
            )}
          </div>

          {sources.length === 0 ? (
            <Empty>
              <EmptyHeader>
                <EmptyTitle>暂未配置远程插件索引源</EmptyTitle>
                <EmptyDescription>添加 JSON Registry URL 后可一键浏览、拉取并热更新第三方插件。</EmptyDescription>
              </EmptyHeader>
            </Empty>
          ) : (
            <div className="flex flex-col gap-3">
              {sources.map((s) => (
                <Card key={s.id}>
                  <CardHeader className="flex flex-row items-center justify-between py-3">
                    <div>
                      <CardTitle className="text-sm">{s.name}</CardTitle>
                      <CardDescription className="font-mono text-xs">{s.index_url}</CardDescription>
                    </div>
                    {isRoot && (
                      <Button variant="outline" size="sm" onClick={() => void syncSource(s.id)}>
                        <RefreshCwIcon data-icon="inline-start" />
                        同步
                      </Button>
                    )}
                  </CardHeader>
                </Card>
              ))}
            </div>
          )}

          {marketplace.length > 0 && (
            <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
              {marketplace.map((m) => (
                <Card key={`${m.source_id}:${m.id}`}>
                  <CardHeader className="pb-2">
                    <CardTitle className="flex items-center justify-between text-base">
                      <span>{m.name}</span>
                      <Badge variant="outline">v{m.version}</Badge>
                    </CardTitle>
                    <CardDescription className="text-xs">{m.source_name}</CardDescription>
                  </CardHeader>
                  <CardContent>
                    <p className="text-xs text-muted-foreground">{m.description || '—'}</p>
                  </CardContent>
                  <CardFooter className="border-t pt-3">
                    <Button
                      size="sm"
                      className="w-full"
                      disabled={!isRoot || m.install_state === 'installed'}
                      onClick={() => void installFromMarketplace(m)}
                    >
                      <DownloadIcon data-icon="inline-start" />
                      {m.install_state === 'installed'
                        ? '已安装最新'
                        : m.install_state === 'update_available'
                          ? '更新插件'
                          : '一键安装'}
                    </Button>
                  </CardFooter>
                </Card>
              ))}
            </div>
          )}
        </TabsContent>
      </Tabs>

      {/* Upload .zip Sheet */}
      <Sheet open={uploadOpen} onOpenChange={setUploadOpen}>
        <SheetContent className="flex flex-col">
          <SheetHeader>
            <SheetTitle>上传安装插件包 (.zip)</SheetTitle>
            <SheetDescription>
              系统将自动执行 Zip-Slip 安全校验、清单解析、可选 uv 依赖安装与隔离子进程导入预检。
            </SheetDescription>
          </SheetHeader>
          <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 py-4">
            <div
              className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border border-dashed p-8 text-center transition-colors hover:bg-muted/50"
              data-active={dragActive || undefined}
              onDragOver={(e) => { e.preventDefault(); setDragActive(true) }}
              onDragLeave={() => setDragActive(false)}
              onDrop={(e) => {
                e.preventDefault()
                setDragActive(false)
                const f = e.dataTransfer.files?.[0]
                if (f) void uploadZip(f)
              }}
              onClick={() => fileRef.current?.click()}
            >
              <input
                ref={fileRef}
                type="file"
                accept=".zip"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0]
                  if (f) void uploadZip(f)
                }}
              />
              {uploading ? <Spinner /> : <UploadIcon className="text-muted-foreground" />}
              <span className="text-sm font-medium">
                {uploading ? '正在校验与预检插件包...' : '拖拽 .zip 到此处或点击选择文件'}
              </span>
              <span className="text-xs text-muted-foreground">最大 50 MiB，需包含 plugin.toml</span>
            </div>
            {preflightLog && (
              <CodeBlock size="sm">
                <CodeBlockHeader>
                  <CodeBlockTitle>预检日志</CodeBlockTitle>
                </CodeBlockHeader>
                <CodeBlockContent wrap className="max-h-72">{preflightLog}</CodeBlockContent>
              </CodeBlock>
            )}
          </div>
          <SheetFooter className="flex-row justify-end border-t pt-3">
            <Button variant="outline" onClick={() => setUploadOpen(false)}>关闭</Button>
          </SheetFooter>
        </SheetContent>
      </Sheet>

      {/* Declarative Config Sheet */}
      <Sheet open={cfgPlugin !== null} onOpenChange={(v) => !v && setCfgPlugin(null)}>
        <SheetContent className="flex flex-col">
          <SheetHeader>
            <SheetTitle>{cfgPlugin?.name} 配置</SheetTitle>
            <SheetDescription>由插件声明式 UI Schema 自动渲染，保存后立即热更新生效。</SheetDescription>
          </SheetHeader>
          <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
            <SchemaFormRenderer
              sections={cfgPlugin?.ui_schema?.settings_sections || []}
              values={cfgValues}
              onChange={(name, val) => setCfgValues((prev) => ({ ...prev, [name]: val }))}
            />
          </div>
          <SheetFooter className="flex-row justify-end gap-2 border-t pt-3">
            <Button variant="outline" onClick={() => setCfgPlugin(null)}>取消</Button>
            <Button disabled={savingCfg} onClick={() => void saveConfig()}>
              {savingCfg && <Spinner data-icon="inline-start" />}
              保存并热应用
            </Button>
          </SheetFooter>
        </SheetContent>
      </Sheet>

      {/* Per-Plugin Behavior Logs Sheet */}
      <Sheet open={logPlugin !== null} onOpenChange={(v) => !v && setLogPlugin(null)}>
        <SheetContent size="xl" className="flex flex-col">
          <SheetHeader>
            <SheetTitle>{logPlugin?.name} 行为日志</SheetTitle>
            <SheetDescription className="font-mono text-xs">{logPlugin?.id}</SheetDescription>
          </SheetHeader>
          <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-4 py-4">
            <div className="flex flex-wrap items-center gap-2">
              <Combobox
                value={logAction}
                onValueChange={setLogAction}
                className="w-36"
                placeholder="全部行为"
                searchPlaceholder="搜索行为..."
                options={PLUGIN_ACTION_OPTIONS}
              />
              <Combobox
                value={logLevel}
                searchable={false}
                onValueChange={setLogLevel}
                className="w-36"
                options={PLUGIN_LEVEL_OPTIONS}
              />
              <Button
                variant="outline"
                size="sm"
                className="ml-auto"
                disabled={loadingLogs || !logPlugin}
                onClick={() => logPlugin && void loadLogsFor(logPlugin.id)}
              >
                {loadingLogs ? (
                  <Spinner data-icon="inline-start" />
                ) : (
                  <RefreshCwIcon data-icon="inline-start" />
                )}
                刷新
              </Button>
            </div>

            {loadingLogs && pluginLogs.length === 0 ? (
              <div className="flex h-32 items-center justify-center">
                <Spinner />
              </div>
            ) : pluginLogs.length === 0 ? (
              <Empty>
                <EmptyHeader>
                  <EmptyTitle>该插件暂无匹配行为日志</EmptyTitle>
                </EmptyHeader>
              </Empty>
            ) : (
              <div className="flex flex-col gap-2">
                {pluginLogs.map((log) => {
                  const lv = pluginLevelBadge(log.level)
                  return (
                    <div key={log.id} className="flex flex-col gap-1.5 rounded-lg border p-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5">
                          <Badge variant="secondary">{pluginActionLabel(log.action)}</Badge>
                          <Badge variant={lv.variant}>{lv.label}</Badge>
                        </div>
                        <span className="text-xs text-muted-foreground tabular-nums">
                          {formatDateTime(log.created_at)}
                        </span>
                      </div>
                      <p className="text-xs leading-relaxed">{log.message}</p>
                      {log.detail && Object.keys(log.detail).length > 0 && (
                        <CodeBlock size="sm">
                          <CodeBlockContent wrap className="max-h-36">
                            {JSON.stringify(log.detail, null, 2)}
                          </CodeBlockContent>
                        </CodeBlock>
                      )}
                    </div>
                  )
                })}
              </div>
            )}
          </div>
          <SheetFooter className="flex-row justify-end border-t pt-3">
            <Button variant="outline" onClick={() => setLogPlugin(null)}>关闭</Button>
          </SheetFooter>
        </SheetContent>
      </Sheet>

      <Sheet open={readmePlugin !== null} onOpenChange={(v) => !v && setReadmePlugin(null)}>
        <SheetContent size="lg" className="flex flex-col">
          <SheetHeader>
            <SheetTitle>{readmePlugin?.name || '插件简介'}</SheetTitle>
            <SheetDescription>
              {readmePlugin?.homepage ? (
                <a
                  href={readmePlugin.homepage}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-primary underline-offset-4 hover:underline"
                >
                  <ExternalLinkIcon className="size-3.5" />
                  打开远程仓库
                </a>
              ) : (
                '插件 README.md 说明'
              )}
            </SheetDescription>
          </SheetHeader>
          <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
            {readmeLoading ? (
              <div className="flex items-center gap-2 text-sm text-muted-foreground">
                <Spinner />
                正在加载简介...
              </div>
            ) : (
              <MarkdownView markdown={readmeMarkdown} />
            )}
          </div>
          <SheetFooter className="flex-row justify-end border-t pt-3">
            <Button variant="outline" onClick={() => setReadmePlugin(null)}>关闭</Button>
          </SheetFooter>
        </SheetContent>
      </Sheet>

      {/* Uninstall Confirm (destructive AlertDialog retained per policy) */}
      <AlertDialog open={uninstallTarget !== null} onOpenChange={(v) => !v && setUninstallTarget(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>卸载插件 {uninstallTarget?.name}？</AlertDialogTitle>
            <AlertDialogDescription>
              此操作将热卸载并移除插件文件，历史关联账号默认保留。
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>取消</AlertDialogCancel>
            <AlertDialogAction onClick={() => void confirmUninstall()}>确认卸载</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      {/* Add Registry Source Sheet */}
      <Sheet open={regOpen} onOpenChange={setRegOpen}>
        <SheetContent className="flex flex-col">
          <SheetHeader>
            <SheetTitle>添加远程插件索引源</SheetTitle>
            <SheetDescription>输入符合 Kanadroute Registry 规范的 JSON 清单 URL。</SheetDescription>
          </SheetHeader>
          <form onSubmit={addRegistry} className="flex min-h-0 flex-1 flex-col">
            <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
              <FieldGroup>
                <Field>
                  <FieldLabel>仓库名称</FieldLabel>
                  <Input value={regName} onChange={(e) => setRegName(e.target.value)} required placeholder="官方插件源" />
                </Field>
                <Field>
                  <FieldLabel>Index JSON URL</FieldLabel>
                  <Input value={regUrl} onChange={(e) => setRegUrl(e.target.value)} required placeholder="https://example.com/plugins/index.json" />
                </Field>
              </FieldGroup>
            </div>
            <SheetFooter className="flex-row justify-end gap-2 border-t pt-3">
              <Button type="button" variant="outline" onClick={() => setRegOpen(false)}>取消</Button>
              <Button type="submit">保存</Button>
            </SheetFooter>
          </form>
        </SheetContent>
      </Sheet>
    </div>
  )
}
