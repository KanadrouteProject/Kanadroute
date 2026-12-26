import { useCallback, useEffect, useMemo, useState } from 'react'
import { useParams } from 'react-router-dom'
import {
  DownloadIcon,
  EyeIcon,
  KeyRoundIcon,
  PlusIcon,
  RefreshCwIcon,
  ScrollTextIcon,
  SearchIcon,
  Settings2Icon,
  StopCircleIcon,
  Trash2Icon,
  UsersIcon,
} from 'lucide-react'
import { toast } from 'sonner'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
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
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import { Input } from '@/components/ui/input'
import { Field, FieldLabel } from '@/components/ui/field'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@/components/ui/input-group'
import { Progress } from '@/components/ui/progress'
import { Separator } from '@/components/ui/separator'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet'
import { Spinner } from '@/components/ui/spinner'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { TaskProgressCard } from '@/components/layout/TaskProgressCard'
import { PluginAuthWizard } from '@/components/plugins/PluginAuthWizard'
import { PluginDetailSections } from '@/components/plugins/PluginDetailSections'
import { SchemaFormRenderer } from '@/components/plugins/SchemaFormRenderer'
import { PluginGlyph } from '@/components/plugins/PluginGlyph'
import { UpstreamModelPicker, type UpstreamModelOption } from '@/components/plugins/UpstreamModelPicker'
import { usePluginNav } from '@/context/plugin-nav'
import { apiFetch } from '@/lib/api'
import { formatDateTime } from '@/lib/format'
import { useTransitionNavigate } from '@/lib/view-transition'
import type {
  AccountActionSpec,
  AccountDTO,
  BuiltinColumnSpec,
  DetailSection,
  PluginBuiltinPageResponse,
  PluginLogDTO,
  SettingsSectionSpec,
} from '@/types'

function readDotPath(obj: Record<string, unknown>, path: string): unknown {
  const parts = path.split('.')
  let cur: unknown = obj
  for (const part of parts) {
    if (cur && typeof cur === 'object' && part in (cur as Record<string, unknown>)) {
      cur = (cur as Record<string, unknown>)[part]
    } else {
      return undefined
    }
  }
  return cur
}

function renderCellValue(acc: AccountDTO, col: BuiltinColumnSpec) {
  const raw = readDotPath(acc as unknown as Record<string, unknown>, col.key)
  if (raw === null || raw === undefined || raw === '') {
    return <span className="text-muted-foreground">{col.empty_text || '—'}</span>
  }
  if (col.format === 'badge') {
    return <Badge variant="outline">{String(raw)}</Badge>
  }
  if (col.format === 'mono') {
    return <span className="font-mono text-xs tabular-nums">{String(raw)}</span>
  }
  if (col.format === 'number') {
    const n = Number(raw)
    return (
      <span className="font-mono text-xs tabular-nums">
        {Number.isNaN(n) ? String(raw) : n.toLocaleString('en-US')}
      </span>
    )
  }
  if (col.format === 'datetime') {
    return <span className="text-xs text-muted-foreground tabular-nums">{formatDateTime(String(raw))}</span>
  }
  if (col.format === 'boolean') {
    return <Badge variant={raw ? 'secondary' : 'outline'}>{raw ? '是' : '否'}</Badge>
  }
  return <span className="text-xs">{String(raw)}</span>
}

export function PluginBuiltinPage() {
  const { pluginId = '', pageId = 'accounts' } = useParams<{ pluginId: string; pageId: string }>()
  const { refreshPluginNav } = usePluginNav()
  const transitionNavigate = useTransitionNavigate()

  const [data, setData] = useState<PluginBuiltinPageResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [regionFilter, setRegionFilter] = useState('all')
  const [search, setSearch] = useState('')
  const [selectedIds, setSelectedIds] = useState<string[]>([])

  // Action busy / confirmations
  const [busyActionKey, setBusyActionKey] = useState<string | null>(null)
  const [confirmAction, setConfirmAction] = useState<{
    account: AccountDTO
    action: AccountActionSpec
  } | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<AccountDTO | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [activeTaskId, setActiveTaskId] = useState<string | null>(null)

  // Auth wizard & Account Detail sheet
  const [wizardOpen, setWizardOpen] = useState(false)
  const [reauthTarget, setReauthTarget] = useState<AccountDTO | null>(null)
  const [detailAccount, setDetailAccount] = useState<AccountDTO | null>(null)
  const [detailSections, setDetailSections] = useState<DetailSection[]>([])
  const [aliasDraft, setAliasDraft] = useState('')
  const [savingAlias, setSavingAlias] = useState(false)
  const [pickerOpen, setPickerOpen] = useState(false)
  const [pickerAccount, setPickerAccount] = useState<AccountDTO | null>(null)
  const [pickerModels, setPickerModels] = useState<UpstreamModelOption[]>([])

  // Plugin config sheet
  const [cfgOpen, setCfgOpen] = useState(false)
  const [cfgValues, setCfgValues] = useState<Record<string, unknown>>({})
  const [cfgSections, setCfgSections] = useState<SettingsSectionSpec[]>([])
  const [savingCfg, setSavingCfg] = useState(false)

  // Plugin logs sheet
  const [logsOpen, setLogsOpen] = useState(false)
  const [logs, setLogs] = useState<PluginLogDTO[]>([])
  const [loadingLogs, setLoadingLogs] = useState(false)

  const load = useCallback(
    async (opts?: { region?: string; q?: string }) => {
      if (!pluginId || !pageId) return
      setLoading(true)
      try {
        const params = new URLSearchParams()
        const reg = opts?.region ?? regionFilter
        const q = opts?.q ?? search
        if (reg && reg !== 'all') params.set('region', reg)
        if (q.trim()) params.set('search', q.trim())
        const qs = params.toString()
        const res = await apiFetch<PluginBuiltinPageResponse>(
          `/api/plugins/${pluginId}/pages/${pageId}${qs ? `?${qs}` : ''}`,
        )
        setData(res)
      } catch (err) {
        toast.error(err instanceof Error ? err.message : '加载插件页面失败')
        setData(null)
      } finally {
        setLoading(false)
      }
    },
    [pluginId, pageId, regionFilter, search],
  )

  useEffect(() => {
    setRegionFilter('all')
    setSearch('')
    setSelectedIds([])
    setDetailAccount(null)
    void load({ region: 'all', q: '' })
  }, [pluginId, pageId])

  useEffect(() => {
    if (data) {
      void load({ region: regionFilter })
    }
  }, [regionFilter])

  const allActions = data?.plugin.ui_schema?.account_actions ?? []
  const actionMap = useMemo(() => {
    const m = new Map<string, AccountActionSpec>()
    for (const a of allActions) m.set(a.id, a)
    return m
  }, [allActions])

  const inlineActionSpecs = useMemo(
    () =>
      (data?.page.inline_actions ?? [])
        .map((id) => actionMap.get(id))
        .filter((x): x is AccountActionSpec => Boolean(x)),
    [data?.page.inline_actions, actionMap],
  )

  const toolbarActionSpecs = useMemo(
    () =>
      (data?.page.toolbar_actions ?? [])
        .map((id) => actionMap.get(id))
        .filter((x): x is AccountActionSpec => Boolean(x)),
    [data?.page.toolbar_actions, actionMap],
  )

  const openDetail = async (acc: AccountDTO) => {
    setDetailAccount(acc)
    setAliasDraft(acc.alias || '')
    setDetailSections([])
    try {
      const res = await apiFetch<{ account: AccountDTO; detail_sections: DetailSection[] }>(
        `/api/accounts/${acc.id}`,
      )
      setDetailAccount(res.account)
      setAliasDraft(res.account.alias || '')
      setDetailSections(res.detail_sections)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '读取账号详情失败')
    }
  }

  const executeSingleAction = async (acc: AccountDTO, actionId: string) => {
    const key = `${acc.id}:${actionId}`
    setBusyActionKey(key)
    try {
      const res = await apiFetch<{ ok: boolean; message: string; data?: { models?: UpstreamModelOption[] } }>(
        `/api/accounts/${acc.id}/actions/${actionId}`,
        { method: 'POST', body: JSON.stringify({}) },
      )
      if (actionId === 'fetch_upstream') {
        if (!res.ok) {
          toast.error(res.message || '从上游获取失败')
          return
        }
        setPickerAccount(acc)
        setPickerModels(res.data?.models ?? [])
        setPickerOpen(true)
        toast.success(res.message || '已从上游获取模型')
        return
      }
      if (res.ok) toast.success(res.message || '操作已完成')
      else toast.error(res.message || '操作失败')
      await Promise.all([load(), refreshPluginNav()])
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '执行失败')
    } finally {
      setBusyActionKey(null)
    }
  }

  const triggerAction = (acc: AccountDTO, action: AccountActionSpec) => {
    if (action.id === 'add_models') return
    if (action.confirm_message) {
      setConfirmAction({ account: acc, action })
      return
    }
    void executeSingleAction(acc, action.id)
  }

  const runBatchAction = async (actionId: string) => {
    try {
      const ids = selectedIds.length > 0 ? selectedIds : undefined
      const res = await apiFetch<{ id: string }>(
        `/api/accounts/batch/actions/${pluginId}/${actionId}`,
        { method: 'POST', body: JSON.stringify({ account_ids: ids }) },
      )
      setActiveTaskId(res.id)
      toast.info(`已启动批量任务: ${actionMap.get(actionId)?.label || actionId}`)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '启动批量任务失败')
    }
  }

  const setAccountStatus = async (acc: AccountDTO, action: 'disable' | 'restore') => {
    try {
      await apiFetch(`/api/accounts/${acc.id}/status`, {
        method: 'PUT',
        body: JSON.stringify({ action }),
      })
      toast.success(action === 'disable' ? '已禁用账号' : '已恢复账号状态')
      await Promise.all([load(), refreshPluginNav()])
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '状态更新失败')
    }
  }

  const releaseReqs = async (acc: AccountDTO) => {
    try {
      const res = await apiFetch<{ cancelled: number }>(`/api/accounts/${acc.id}/release-requests`, {
        method: 'POST',
      })
      toast.success(`已取消 ${res.cancelled} 个在途请求`)
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '操作失败')
    }
  }

  const confirmDelete = async () => {
    if (!deleteTarget) return
    setDeleting(true)
    try {
      await apiFetch(`/api/accounts/${deleteTarget.id}`, { method: 'DELETE' })
      toast.success('已删除账号')
      if (detailAccount?.id === deleteTarget.id) setDetailAccount(null)
      setDeleteTarget(null)
      await Promise.all([load(), refreshPluginNav()])
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '删除失败')
    } finally {
      setDeleting(false)
    }
  }

  const openConfigSheet = async () => {
    setCfgOpen(true)
    try {
      const res = await apiFetch<{
        config: Record<string, unknown>
        ui_schema?: { settings_sections?: SettingsSectionSpec[] }
      }>(`/api/plugins/${pluginId}/config`)
      setCfgValues(res.config || {})
      setCfgSections(res.ui_schema?.settings_sections || data?.plugin.ui_schema?.settings_sections || [])
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '读取插件配置失败')
    }
  }

  const saveConfig = async (e: React.FormEvent) => {
    e.preventDefault()
    setSavingCfg(true)
    try {
      await apiFetch(`/api/plugins/${pluginId}/config`, {
        method: 'PUT',
        body: JSON.stringify({ config: cfgValues }),
      })
      toast.success('插件配置已热更新')
      setCfgOpen(false)
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '保存失败')
    } finally {
      setSavingCfg(false)
    }
  }

  const openLogsSheet = async () => {
    setLogsOpen(true)
    setLoadingLogs(true)
    try {
      const res = await apiFetch<{ items: PluginLogDTO[] }>(
        `/api/plugins/${pluginId}/logs?page_size=100`,
      )
      setLogs(res.items)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '读取行为日志失败')
    } finally {
      setLoadingLogs(false)
    }
  }

  if (loading && !data) {
    return (
      <div className="flex flex-1 items-center justify-center py-20">
        <Spinner />
      </div>
    )
  }

  if (!data) {
    return (
      <Card>
        <CardContent className="py-12">
          <Empty>
            <EmptyHeader>
              <EmptyTitle>无法加载插件工作台</EmptyTitle>
              <EmptyDescription>插件可能已停用或未声明该内置页面。</EmptyDescription>
            </EmptyHeader>
            <Button variant="outline" size="sm" onClick={() => transitionNavigate('/admin/accounts')}>
              返回上游账号池
            </Button>
          </Empty>
        </CardContent>
      </Card>
    )
  }

  const { plugin, page, payload, accounts, summary } = data
  const regions = (plugin.manifest.regions ?? []).filter(Boolean)
  const healthPct = summary.total > 0 ? Math.round((summary.healthy / summary.total) * 100) : 0
  const columns = page.columns ?? []

  return (
    <div className="flex flex-col gap-6">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 items-start gap-3">
          <div className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
            <PluginGlyph
              iconUrl={plugin.icon_url}
              icon={plugin.icon || page.icon}
              alt=""
              className="size-5"
            />
          </div>
          <div className="flex min-w-0 flex-col gap-1">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="truncate text-2xl font-semibold tracking-tight">
                {page.title || page.label}
              </h1>
              <Badge variant="outline" className="font-mono text-xs">
                v{plugin.version}
              </Badge>
              <Badge variant={plugin.source === 'builtin' ? 'secondary' : 'outline'}>
                {plugin.source === 'builtin' ? '官方内置' : '上传插件'}
              </Badge>
            </div>
            {page.description && (
              <p className="text-sm text-muted-foreground">{page.description}</p>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button variant="ghost" size="sm" onClick={() => transitionNavigate('/admin/accounts')}>
            <UsersIcon data-icon="inline-start" />
            统一账号池
          </Button>
          <Button variant="outline" size="sm" onClick={() => void openConfigSheet()}>
            <Settings2Icon data-icon="inline-start" />
            插件配置
          </Button>
          <Button variant="outline" size="sm" onClick={() => void openLogsSheet()}>
            <ScrollTextIcon data-icon="inline-start" />
            行为日志
          </Button>
          <Button variant="outline" size="sm" disabled={loading} onClick={() => void load()}>
            {loading ? <Spinner data-icon="inline-start" /> : <RefreshCwIcon data-icon="inline-start" />}
            刷新
          </Button>
          {page.kind === 'accounts' && (
            <Button
              size="sm"
              onClick={() => {
                setReauthTarget(null)
                setWizardOpen(true)
              }}
            >
              <PlusIcon data-icon="inline-start" />
              添加账号
            </Button>
          )}
        </div>
      </div>

      {/* Plugin Banner & Dynamic Alerts */}
      {page.banner && (
        <Alert>
          <AlertDescription>{page.banner}</AlertDescription>
        </Alert>
      )}
      {payload.alerts.map((al, idx) => (
        <Alert key={idx} variant={al.variant === 'destructive' ? 'destructive' : 'default'}>
          {al.title && <AlertTitle>{al.title}</AlertTitle>}
          <AlertDescription>{al.message}</AlertDescription>
        </Alert>
      ))}

      {/* Dynamic KPI Cards */}
      {payload.stats.length > 0 && (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {payload.stats.map((st) => (
            <Card key={st.id}>
              <CardHeader className="pb-2">
                <div className="flex items-center justify-between gap-2">
                  <CardDescription>{st.label}</CardDescription>
                  {st.badge && <Badge variant="outline">{st.badge}</Badge>}
                </div>
                <CardTitle className="text-2xl tabular-nums">{st.value}</CardTitle>
              </CardHeader>
              {st.description && (
                <CardContent className="text-xs text-muted-foreground">{st.description}</CardContent>
              )}
            </Card>
          ))}
        </div>
      )}

      {/* Health Bar */}
      {page.kind === 'accounts' && page.show_health_card && (
        <Card>
          <CardHeader className="pb-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <CardTitle className="text-sm font-medium">
                {plugin.name} 账号健康概览（共 {summary.total}）
              </CardTitle>
              <div className="flex flex-wrap gap-2 text-xs tabular-nums">
                <Badge variant="secondary">健康 {summary.healthy}</Badge>
                {summary.cooling > 0 && <Badge variant="outline">冷却 {summary.cooling}</Badge>}
                {summary.reauth_required > 0 && (
                  <Badge variant="destructive">需重登 {summary.reauth_required}</Badge>
                )}
                {summary.disabled > 0 && <Badge variant="outline">禁用 {summary.disabled}</Badge>}
              </div>
            </div>
          </CardHeader>
          <CardContent>
            <Progress value={healthPct} />
          </CardContent>
        </Card>
      )}

      {/* Custom Plugin Sections */}
      <PluginDetailSections sections={payload.sections} />

      {/* Accounts Workspace Table */}
      {page.kind === 'accounts' && (
        <Card>
          <CardHeader className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2">
                {page.show_region_filter && regions.length > 1 && (
                  <ToggleGroup
                    type="single"
                    size="sm"
                    variant="outline"
                    value={regionFilter}
                    onValueChange={(v) => {
                      if (v) {
                        setRegionFilter(v)
                        setSelectedIds([])
                      }
                    }}
                  >
                    <ToggleGroupItem value="all">全部区域</ToggleGroupItem>
                    {regions.map((r) => (
                      <ToggleGroupItem key={r} value={r}>
                        {r.toUpperCase()}
                      </ToggleGroupItem>
                    ))}
                  </ToggleGroup>
                )}
                <InputGroup className="w-64">
                  <InputGroupAddon>
                    <SearchIcon />
                  </InputGroupAddon>
                  <InputGroupInput
                    placeholder="搜索备注 / UID / 邮箱 / 设备 ID..."
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    onKeyDown={(e) => e.key === 'Enter' && void load()}
                  />
                </InputGroup>
              </div>

              {toolbarActionSpecs.length > 0 && (
                <div className="flex flex-wrap items-center gap-2">
                  {toolbarActionSpecs.map((act) => (
                    <Button
                      key={act.id}
                      size="sm"
                      variant={act.variant}
                      onClick={() => void runBatchAction(act.id)}
                    >
                      批量{act.label}
                      {selectedIds.length > 0 ? ` (${selectedIds.length})` : ''}
                    </Button>
                  ))}
                </div>
              )}
            </div>
          </CardHeader>
          <CardContent>
            {accounts.length === 0 ? (
              <Empty>
                <EmptyHeader>
                  <EmptyTitle>当前暂无 {plugin.name} 账号</EmptyTitle>
                  <EmptyDescription>
                    点击右上角「添加账号」，按 {plugin.name} 专属向导完成授权或凭证导入。
                  </EmptyDescription>
                </EmptyHeader>
              </Empty>
            ) : (
              <div className="overflow-x-auto">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead className="w-10">
                        <Checkbox
                          checked={selectedIds.length === accounts.length && accounts.length > 0}
                          onCheckedChange={(chk) =>
                            setSelectedIds(chk ? accounts.map((a) => a.id) : [])
                          }
                        />
                      </TableHead>
                      <TableHead>账号</TableHead>
                      {columns.map((col) => (
                        <TableHead
                          key={col.key}
                          className={col.align === 'right' ? 'text-right' : undefined}
                        >
                          {col.label}
                        </TableHead>
                      ))}
                      <TableHead>状态</TableHead>
                      <TableHead className="text-right">操作</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {accounts.map((acc) => (
                      <TableRow key={acc.id}>
                        <TableCell>
                          <Checkbox
                            checked={selectedIds.includes(acc.id)}
                            onCheckedChange={(chk) =>
                              setSelectedIds((prev) =>
                                chk ? [...prev, acc.id] : prev.filter((x) => x !== acc.id),
                              )
                            }
                          />
                        </TableCell>
                        <TableCell>
                          <div className="flex flex-col gap-0.5">
                            <span className="font-medium">
                              {acc.alias || acc.external_uid || acc.id.slice(0, 8)}
                            </span>
                            <span className="font-mono text-[11px] text-muted-foreground">
                              {acc.id.slice(0, 10)}
                            </span>
                          </div>
                        </TableCell>
                        {columns.map((col) => (
                          <TableCell
                            key={col.key}
                            className={col.align === 'right' ? 'text-right' : undefined}
                          >
                            {renderCellValue(acc, col)}
                          </TableCell>
                        ))}
                        <TableCell>
                          {acc.reauth_required ? (
                            <Badge variant="destructive">需重登</Badge>
                          ) : acc.manual_disabled || !acc.enabled ? (
                            <Badge variant="outline">已禁用</Badge>
                          ) : acc.cooldown_remaining > 0 ? (
                            <Badge variant="outline" className="tabular-nums">
                              冷却 {acc.cooldown_remaining}s
                            </Badge>
                          ) : (
                            <Badge variant="secondary">健康</Badge>
                          )}
                        </TableCell>
                        <TableCell className="text-right">
                          <div className="flex flex-wrap items-center justify-end gap-1">
                            {inlineActionSpecs
                              .filter((act) => !act.region_filter || act.region_filter === acc.region)
                              .map((act) => {
                                const busy = busyActionKey === `${acc.id}:${act.id}`
                                return (
                                  <Button
                                    key={act.id}
                                    variant={act.variant}
                                    size="sm"
                                    disabled={busy}
                                    onClick={() => triggerAction(acc, act)}
                                  >
                                    {busy && <Spinner data-icon="inline-start" />}
                                    {act.label}
                                  </Button>
                                )
                              })}
                            <Button
                              variant="ghost"
                              size="icon-sm"
                              onClick={() => void openDetail(acc)}
                              aria-label="详情"
                            >
                              <EyeIcon />
                            </Button>
                            {acc.reauth_required && (
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => {
                                  setReauthTarget(acc)
                                  setWizardOpen(true)
                                }}
                              >
                                <KeyRoundIcon data-icon="inline-start" />
                                重登
                              </Button>
                            )}
                            <Button
                              variant="ghost"
                              size="icon-sm"
                              onClick={() => setDeleteTarget(acc)}
                              aria-label="删除"
                            >
                              <Trash2Icon />
                            </Button>
                          </div>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {/* Scheduled Jobs Card */}
      {page.show_jobs_card && plugin.jobs.length > 0 && (
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-base">插件定时任务</CardTitle>
            <CardDescription>由微内核统一调度管理，修改插件配置后自动重排。</CardDescription>
          </CardHeader>
          <CardContent className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>任务名称</TableHead>
                  <TableHead>触发规则</TableHead>
                  <TableHead>状态</TableHead>
                  <TableHead>上次执行</TableHead>
                  <TableHead>下次执行</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {plugin.jobs.map((j) => (
                  <TableRow key={j.full_id}>
                    <TableCell className="font-medium">{j.label}</TableCell>
                    <TableCell className="font-mono text-xs text-muted-foreground">
                      {j.cron || j.trigger}
                    </TableCell>
                    <TableCell>
                      <Badge variant={j.enabled ? 'secondary' : 'outline'}>
                        {j.enabled ? '启用' : '停用'}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-xs text-muted-foreground tabular-nums">
                      {formatDateTime(j.last_run_at)}
                    </TableCell>
                    <TableCell className="text-xs text-muted-foreground tabular-nums">
                      {formatDateTime(j.next_run_at)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}

      {/* Scoped Plugin Auth Wizard */}
      <PluginAuthWizard
        open={wizardOpen}
        onOpenChange={setWizardOpen}
        plugins={[plugin]}
        defaultPluginId={plugin.id}
        reauthAccountId={reauthTarget?.id}
        onSuccess={() => {
          void load()
          void refreshPluginNav()
        }}
      />

      {/* Account Detail Sheet */}
      <Sheet open={detailAccount !== null} onOpenChange={(v) => !v && setDetailAccount(null)}>
        <SheetContent className="flex flex-col">
          <SheetHeader>
            <SheetTitle>
              {detailAccount?.alias || detailAccount?.external_uid || '账号详情'}
            </SheetTitle>
            <SheetDescription className="font-mono text-xs">{detailAccount?.id}</SheetDescription>
          </SheetHeader>
          {detailAccount && (
            <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 py-4">
              <div className="flex flex-wrap gap-2">
                {allActions
                  .filter((act) => act.id !== 'add_models' && (!act.region_filter || act.region_filter === detailAccount.region))
                  .map((act) => (
                    <Button
                      key={act.id}
                      size="sm"
                      variant={act.variant}
                      disabled={busyActionKey === `${detailAccount.id}:${act.id}`}
                      onClick={() => triggerAction(detailAccount, act)}
                    >
                      {busyActionKey === `${detailAccount.id}:${act.id}` && (
                        <Spinner data-icon="inline-start" />
                      )}
                      {act.label}
                    </Button>
                  ))}
                <Button size="sm" variant="outline" onClick={() => void releaseReqs(detailAccount)}>
                  <StopCircleIcon data-icon="inline-start" />
                  释放并发
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() =>
                    void setAccountStatus(
                      detailAccount,
                      detailAccount.manual_disabled ? 'restore' : 'disable',
                    )
                  }
                >
                  {detailAccount.manual_disabled ? '恢复' : '手动禁用'}
                </Button>
                {plugin.ui_schema?.supports_export && (
                  <Button size="sm" variant="outline" asChild>
                    <a href={`/api/accounts/${detailAccount.id}/export`}>
                      <DownloadIcon data-icon="inline-start" />
                      导出凭证
                    </a>
                  </Button>
                )}
              </div>
              <Field>
                <FieldLabel htmlFor="plugin-account-alias">账号别名</FieldLabel>
                <div className="flex items-center gap-2">
                  <Input
                    id="plugin-account-alias"
                    value={aliasDraft}
                    onChange={(e) => setAliasDraft(e.target.value)}
                    placeholder="便于识别的备注名称"
                  />
                  <Button
                    size="sm"
                    disabled={savingAlias}
                    onClick={async () => {
                      if (!detailAccount) return
                      setSavingAlias(true)
                      try {
                        const res = await apiFetch<{ account: AccountDTO }>(`/api/accounts/${detailAccount.id}`, {
                          method: 'PATCH',
                          body: JSON.stringify({ alias: aliasDraft }),
                        })
                        setDetailAccount(res.account)
                        toast.success('别名已保存')
                        await load()
                      } catch (err) {
                        toast.error(err instanceof Error ? err.message : '保存别名失败')
                      } finally {
                        setSavingAlias(false)
                      }
                    }}
                  >
                    保存别名
                  </Button>
                </div>
              </Field>
              <Separator />
              <PluginDetailSections sections={detailSections} />
              {detailAccount.last_error && (
                <Alert variant="destructive">
                  <AlertTitle>最近错误</AlertTitle>
                  <AlertDescription className="break-all">{detailAccount.last_error}</AlertDescription>
                </Alert>
              )}
            </div>
          )}
        </SheetContent>
      </Sheet>

      {/* Plugin Config Sheet */}
      <Sheet open={cfgOpen} onOpenChange={setCfgOpen}>
        <SheetContent size="xl" className="flex flex-col">
          <SheetHeader>
            <SheetTitle>{plugin.name} · 运行配置</SheetTitle>
            <SheetDescription>配置保存后将立即热更新至插件运行时并重排定时任务。</SheetDescription>
          </SheetHeader>
          <form onSubmit={saveConfig} className="flex min-h-0 flex-1 flex-col">
            <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
              <SchemaFormRenderer
                sections={cfgSections}
                values={cfgValues}
                onChange={(name, val) => setCfgValues((p) => ({ ...p, [name]: val }))}
              />
            </div>
            <SheetFooter className="flex-row justify-end gap-2 border-t pt-3">
              <Button type="button" variant="outline" onClick={() => setCfgOpen(false)}>
                取消
              </Button>
              <Button type="submit" disabled={savingCfg}>
                {savingCfg && <Spinner data-icon="inline-start" />}
                保存配置
              </Button>
            </SheetFooter>
          </form>
        </SheetContent>
      </Sheet>

      {/* Plugin Logs Sheet */}
      <Sheet open={logsOpen} onOpenChange={setLogsOpen}>
        <SheetContent size="xl" className="flex flex-col">
          <SheetHeader>
            <SheetTitle>{plugin.name} · 行为日志</SheetTitle>
            <SheetDescription>最近 100 条生命周期、动作、配置与模型热同步日志（已脱敏）。</SheetDescription>
          </SheetHeader>
          <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
            {loadingLogs ? (
              <div className="flex items-center justify-center py-12">
                <Spinner />
              </div>
            ) : logs.length === 0 ? (
              <Empty>
                <EmptyHeader>
                  <EmptyTitle>暂无行为日志</EmptyTitle>
                </EmptyHeader>
              </Empty>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>时间</TableHead>
                    <TableHead>动作</TableHead>
                    <TableHead>级别</TableHead>
                    <TableHead>说明</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {logs.map((l) => (
                    <TableRow key={l.id}>
                      <TableCell className="text-xs text-muted-foreground tabular-nums whitespace-nowrap">
                        {formatDateTime(l.created_at)}
                      </TableCell>
                      <TableCell className="font-mono text-xs">{l.action}</TableCell>
                      <TableCell>
                        <Badge variant={l.level === 'error' ? 'destructive' : l.level === 'warning' ? 'outline' : 'secondary'}>
                          {l.level}
                        </Badge>
                      </TableCell>
                      <TableCell className="text-xs">{l.message}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </div>
        </SheetContent>
      </Sheet>

      {/* Action Confirmation AlertDialog */}
      <AlertDialog open={!!confirmAction} onOpenChange={(o) => !o && setConfirmAction(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>确认执行「{confirmAction?.action.label}」？</AlertDialogTitle>
            <AlertDialogDescription>{confirmAction?.action.confirm_message}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>取消</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                if (confirmAction) {
                  void executeSingleAction(confirmAction.account, confirmAction.action.id)
                  setConfirmAction(null)
                }
              }}
            >
              确认执行
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      {/* Delete Account AlertDialog */}
      <AlertDialog open={!!deleteTarget} onOpenChange={(o) => !o && setDeleteTarget(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              确认删除账号「{deleteTarget?.alias || deleteTarget?.external_uid || deleteTarget?.id.slice(0, 8)}」？
            </AlertDialogTitle>
            <AlertDialogDescription>删除后该账号凭证与状态将永久移除，不可恢复。</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>取消</AlertDialogCancel>
            <AlertDialogAction
              disabled={deleting}
              onClick={(e) => {
                e.preventDefault()
                void confirmDelete()
              }}
            >
              {deleting && <Spinner data-icon="inline-start" />}
              确认删除
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <TaskProgressCard taskId={activeTaskId} onClose={() => setActiveTaskId(null)} />

      <UpstreamModelPicker
        open={pickerOpen}
        accountId={pickerAccount?.id ?? null}
        accountLabel={pickerAccount?.alias || pickerAccount?.external_uid || pickerAccount?.id}
        models={pickerModels}
        onOpenChange={setPickerOpen}
        onAdded={() => {
          void load()
          void refreshPluginNav()
        }}
      />
    </div>
  )
}
