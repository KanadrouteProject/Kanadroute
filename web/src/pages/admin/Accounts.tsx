import { useEffect, useMemo, useState } from 'react'
import {
  DownloadIcon,
  PlusIcon,
  RefreshCwIcon,
  StopCircleIcon,
} from 'lucide-react'
import { toast } from 'sonner'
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
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Progress } from '@/components/ui/progress'
import { Combobox } from '@/components/ui/combobox'
import { Input } from '@/components/ui/input'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { Spinner } from '@/components/ui/spinner'
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import { Separator } from '@/components/ui/separator'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import {
  AccountCard,
  AccountCardGrid,
  AccountSelectionBar,
  buildDefaultAccountFields,
} from '@/components/plugins/AccountCardGrid'
import { PluginAuthWizard } from '@/components/plugins/PluginAuthWizard'
import { PluginDetailSections } from '@/components/plugins/PluginDetailSections'
import { UpstreamModelPicker, type UpstreamModelOption } from '@/components/plugins/UpstreamModelPicker'
import { TaskProgressCard } from '@/components/layout/TaskProgressCard'
import { usePluginNav } from '@/context/plugin-nav'
import { apiFetch } from '@/lib/api'
import type { AccountDTO, DetailSection, PluginDTO } from '@/types'

interface AccountsResponse {
  accounts: AccountDTO[]
  summary: { total: number; healthy: number; reauth_required: number; cooling: number; disabled: number }
}

export function AdminAccountsPage() {
  const { refreshPluginNav } = usePluginNav()
  const [plugins, setPlugins] = useState<PluginDTO[]>([])
  const [data, setData] = useState<AccountsResponse>({
    accounts: [],
    summary: { total: 0, healthy: 0, reauth_required: 0, cooling: 0, disabled: 0 },
  })
  const [pluginFilter, setPluginFilter] = useState('all')
  const [search, setSearch] = useState('')
  const [orphanCount, setOrphanCount] = useState(0)
  const [cleaningOrphans, setCleaningOrphans] = useState(false)
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [wizardOpen, setWizardOpen] = useState(false)
  const [reauthTarget, setReauthTarget] = useState<AccountDTO | null>(null)
  const [detailAccount, setDetailAccount] = useState<AccountDTO | null>(null)
  const [detailSections, setDetailSections] = useState<DetailSection[]>([])
  const [aliasDraft, setAliasDraft] = useState('')
  const [savingAlias, setSavingAlias] = useState(false)
  const [concurrencyDraft, setConcurrencyDraft] = useState('0')
  const [savingConcurrency, setSavingConcurrency] = useState(false)
  const [pickerOpen, setPickerOpen] = useState(false)
  const [pickerAccount, setPickerAccount] = useState<AccountDTO | null>(null)
  const [pickerModels, setPickerModels] = useState<UpstreamModelOption[]>([])
  const [activeTaskId, setActiveTaskId] = useState<string | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<AccountDTO | null>(null)
  const [deleting, setDeleting] = useState(false)

  const pluginMap = useMemo(() => new Map(plugins.map((p) => [p.id, p])), [plugins])

  const load = async () => {
    const q = new URLSearchParams()
    if (pluginFilter !== 'all') q.set('plugin_id', pluginFilter)
    if (search.trim()) q.set('search', search.trim())
    const [pRes, aRes] = await Promise.all([
      apiFetch<{ plugins: PluginDTO[] }>('/api/plugins'),
      apiFetch<AccountsResponse>(`/api/accounts?${q.toString()}`),
    ])
    setPlugins(pRes.plugins)
    setData(aRes)
    setSelectedIds((prev) => prev.filter((id) => aRes.accounts.some((a) => a.id === id)))
    void refreshPluginNav()
    try {
      const orphanRes = await apiFetch<{ total: number }>('/api/accounts/aliases/orphans')
      setOrphanCount(orphanRes.total)
    } catch {
      setOrphanCount(0)
    }
  }

  useEffect(() => {
    void load()
  }, [pluginFilter, search])

  const openDetail = async (acc: AccountDTO) => {
    setDetailAccount(acc)
    setAliasDraft(acc.alias || '')
    setConcurrencyDraft(String(acc.concurrency_limit ?? 0))
    setDetailSections([])
    try {
      const res = await apiFetch<{ account: AccountDTO; detail_sections: DetailSection[] }>(
        `/api/accounts/${acc.id}`,
      )
      setDetailAccount(res.account)
      setAliasDraft(res.account.alias || '')
      setConcurrencyDraft(String(res.account.concurrency_limit ?? 0))
      setDetailSections(res.detail_sections)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '读取详情失败')
    }
  }

  const runAction = async (acc: AccountDTO, actionId: string) => {
    if (actionId === 'add_models') return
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
      if (res.ok) toast.success(res.message || '操作完成')
      else toast.error(res.message || '操作失败')
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '执行失败')
    }
  }

  const runBatch = async (pluginId: string, actionId: string) => {
    try {
      const ids = selectedIds.length > 0 ? selectedIds : undefined
      const res = await apiFetch<{ id: string }>(`/api/accounts/batch/actions/${pluginId}/${actionId}`, {
        method: 'POST',
        body: JSON.stringify({ account_ids: ids }),
      })
      setActiveTaskId(res.id)
      toast.info(`已启动批量任务: ${pluginId} · ${actionId}`)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '启动批量任务失败')
    }
  }

  const setStatus = async (acc: AccountDTO, action: 'disable' | 'restore') => {
    try {
      await apiFetch(`/api/accounts/${acc.id}/status`, {
        method: 'PUT',
        body: JSON.stringify({ action }),
      })
      toast.success(action === 'disable' ? '已禁用账号' : '已恢复账号状态')
      await load()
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
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '删除失败')
    } finally {
      setDeleting(false)
    }
  }

  const healthPct =
    data.summary.total > 0 ? Math.round((data.summary.healthy / data.summary.total) * 100) : 0
  const selectedPluginObj = plugins.find((p) => p.id === pluginFilter)
  const batchActions = (selectedPluginObj?.ui_schema?.account_actions || []).filter((a) => a.supports_batch)

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">上游账号池</h1>
          <p className="text-sm text-muted-foreground">跨插件统一健康管理、OAuth 向导、批量签到/旅行与实时并发释放</p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={() => void load()}>
            <RefreshCwIcon data-icon="inline-start" />
            刷新
          </Button>
          <Button size="sm" onClick={() => { setReauthTarget(null); setWizardOpen(true) }}>
            <PlusIcon data-icon="inline-start" />
            添加账号
          </Button>
        </div>
      </div>

      <Card>
        <CardHeader className="pb-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle className="text-sm font-medium">池健康概览</CardTitle>
            <div className="flex flex-wrap gap-2 text-xs tabular-nums">
              <Badge variant="secondary">健康 {data.summary.healthy}</Badge>
              {data.summary.cooling > 0 && <Badge variant="outline">冷却 {data.summary.cooling}</Badge>}
              {data.summary.reauth_required > 0 && <Badge variant="destructive">需重登 {data.summary.reauth_required}</Badge>}
              {data.summary.disabled > 0 && <Badge variant="outline">禁用 {data.summary.disabled}</Badge>}
            </div>
          </div>
        </CardHeader>
        <CardContent>
          <Progress value={healthPct} />
        </CardContent>
      </Card>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <Combobox
            value={pluginFilter}
            onValueChange={(v) => { setPluginFilter(v); setSelectedIds([]) }}
            className="w-48"
            placeholder="全部插件"
            searchPlaceholder="搜索插件..."
            options={[
              { value: 'all', label: '全部插件' },
              ...plugins.map((p) => ({
                value: p.id,
                label: p.name,
                keywords: [p.id],
              })),
            ]}
          />
          <Input
            className="w-56"
            placeholder="搜索别名 / UID / 邮箱..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && void load()}
          />
          {orphanCount > 0 && (
            <Button
              size="sm"
              variant="outline"
              disabled={cleaningOrphans}
              onClick={async () => {
                setCleaningOrphans(true)
                try {
                  const res = await apiFetch<{ removed: number }>('/api/accounts/aliases/orphans/cleanup', {
                    method: 'POST',
                  })
                  toast.success(`已清理 ${res.removed} 条卸载插件后残留的别名`)
                  await load()
                } catch (err) {
                  toast.error(err instanceof Error ? err.message : '清理残留别名失败')
                } finally {
                  setCleaningOrphans(false)
                }
              }}
            >
              清理残留别名 ({orphanCount})
            </Button>
          )}
        </div>

        {pluginFilter !== 'all' && batchActions.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            {batchActions.map((act) => (
              <Button
                key={act.id}
                size="sm"
                variant="outline"
                onClick={() => void runBatch(pluginFilter, act.id)}
              >
                批量{act.label}
                {selectedIds.length > 0 ? ` (${selectedIds.length})` : ''}
              </Button>
            ))}
          </div>
        )}
      </div>

      {data.accounts.length === 0 ? (
        <Card>
          <CardContent className="py-12">
            <Empty>
              <EmptyHeader>
                <EmptyTitle>暂无上游账号</EmptyTitle>
                <EmptyDescription>点击右上角「添加账号」，按插件向导完成 OAuth 授权或凭证导入。</EmptyDescription>
              </EmptyHeader>
            </Empty>
          </CardContent>
        </Card>
      ) : (
        <div className="flex flex-col gap-3">
          <AccountSelectionBar
            idPrefix="accounts-pool"
            total={data.accounts.length}
            selectedCount={selectedIds.length}
            allSelected={selectedIds.length === data.accounts.length && data.accounts.length > 0}
            onToggleAll={(chk) => setSelectedIds(chk ? data.accounts.map((a) => a.id) : [])}
            onClearSelection={() => setSelectedIds([])}
          />
          <AccountCardGrid>
            {data.accounts.map((a) => {
              const p = pluginMap.get(a.plugin_id)
              return (
                <AccountCard
                  key={a.id}
                  account={a}
                  selected={selectedIds.includes(a.id)}
                  onSelectedChange={(chk) =>
                    setSelectedIds((prev) => (chk ? [...prev, a.id] : prev.filter((x) => x !== a.id)))
                  }
                  fields={buildDefaultAccountFields(a)}
                  plugin={{
                    name: p?.name || a.plugin_id,
                    icon: p?.icon || (typeof p?.manifest?.icon === 'string' ? p.manifest.icon : null),
                    iconUrl: p?.icon_url,
                  }}
                  onOpenDetail={() => void openDetail(a)}
                  onReauth={() => {
                    setReauthTarget(a)
                    setWizardOpen(true)
                  }}
                  onDelete={() => setDeleteTarget(a)}
                />
              )
            })}
          </AccountCardGrid>
        </div>
      )}

      <PluginAuthWizard
        open={wizardOpen}
        onOpenChange={setWizardOpen}
        plugins={plugins}
        defaultPluginId={reauthTarget?.plugin_id || (pluginFilter !== 'all' ? pluginFilter : undefined)}
        reauthAccountId={reauthTarget?.id}
        onSuccess={() => void load()}
      />

      <Sheet open={detailAccount !== null} onOpenChange={(v) => !v && setDetailAccount(null)}>
        <SheetContent className="flex flex-col">
          <SheetHeader>
            <SheetTitle>{detailAccount?.alias || detailAccount?.external_uid || '账号详情'}</SheetTitle>
            <SheetDescription className="font-mono text-xs">{detailAccount?.id}</SheetDescription>
          </SheetHeader>
          {detailAccount && (
            <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 py-4">
              <div className="flex flex-wrap gap-2">
                {(plugins.find((p) => p.id === detailAccount.plugin_id)?.ui_schema?.account_actions || [])
                  .filter((act) => act.id !== 'add_models' && (!act.region_filter || act.region_filter === detailAccount.region))
                  .map((act) => (
                    <Button key={act.id} size="sm" variant={act.variant} onClick={() => void runAction(detailAccount, act.id)}>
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
                  onClick={() => void setStatus(detailAccount, detailAccount.manual_disabled ? 'restore' : 'disable')}
                >
                  {detailAccount.manual_disabled ? '恢复' : '手动禁用'}
                </Button>
                {plugins.find((p) => p.id === detailAccount.plugin_id)?.ui_schema?.supports_export && (
                  <Button size="sm" variant="outline" asChild>
                    <a href={`/api/accounts/${detailAccount.id}/export`}>
                      <DownloadIcon data-icon="inline-start" />
                      导出凭证
                    </a>
                  </Button>
                )}
              </div>
              <Field>
                <FieldLabel htmlFor="account-alias">账号别名</FieldLabel>
                <div className="flex items-center gap-2">
                  <Input
                    id="account-alias"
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
              <Field>
                <FieldLabel htmlFor="account-concurrency">单账号并发上限</FieldLabel>
                <div className="flex items-center gap-2">
                  <Input
                    id="account-concurrency"
                    type="number"
                    min={0}
                    value={concurrencyDraft}
                    onChange={(e) => setConcurrencyDraft(e.target.value)}
                    placeholder="0 表示跟随插件默认"
                  />
                  <Button
                    size="sm"
                    disabled={savingConcurrency}
                    onClick={async () => {
                      if (!detailAccount) return
                      setSavingConcurrency(true)
                      try {
                        const nextLimit = Math.max(0, Math.floor(Number(concurrencyDraft) || 0))
                        const res = await apiFetch<{ account: AccountDTO }>(`/api/accounts/${detailAccount.id}`, {
                          method: 'PATCH',
                          body: JSON.stringify({ concurrency_limit: nextLimit }),
                        })
                        setDetailAccount(res.account)
                        setConcurrencyDraft(String(res.account.concurrency_limit ?? 0))
                        const detailRes = await apiFetch<{ account: AccountDTO; detail_sections: DetailSection[] }>(
                          `/api/accounts/${detailAccount.id}`,
                        )
                        setDetailAccount(detailRes.account)
                        setDetailSections(detailRes.detail_sections)
                        toast.success('单账号并发上限已保存')
                        await load()
                      } catch (err) {
                        toast.error(err instanceof Error ? err.message : '保存并发上限失败')
                      } finally {
                        setSavingConcurrency(false)
                      }
                    }}
                  >
                    保存并发
                  </Button>
                </div>
                <FieldDescription>
                  0 表示跟随插件默认（当前生效：
                  {(detailAccount.effective_concurrency_limit ?? detailAccount.concurrency_limit) > 0
                    ? detailAccount.effective_concurrency_limit ?? detailAccount.concurrency_limit
                    : '不限'}
                  ）。
                </FieldDescription>
              </Field>
              <Separator />
              <PluginDetailSections sections={detailSections} />
              {detailAccount.last_error && (
                <Card>
                  <CardHeader className="pb-2">
                    <CardTitle className="text-sm text-destructive">最近错误</CardTitle>
                  </CardHeader>
                  <CardContent className="text-xs text-muted-foreground break-all">
                    {detailAccount.last_error}
                  </CardContent>
                </Card>
              )}
            </div>
          )}
        </SheetContent>
      </Sheet>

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
        }}
      />
    </div>
  )
}
