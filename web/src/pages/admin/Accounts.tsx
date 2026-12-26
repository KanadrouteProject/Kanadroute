import { useEffect, useState } from 'react'
import {
  DownloadIcon,
  EyeIcon,
  KeyRoundIcon,
  PlusIcon,
  RefreshCwIcon,
  StopCircleIcon,
  Trash2Icon,
} from 'lucide-react'
import { toast } from 'sonner'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Progress } from '@/components/ui/progress'
import { Checkbox } from '@/components/ui/checkbox'
import { Combobox } from '@/components/ui/combobox'
import { Input } from '@/components/ui/input'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import { Separator } from '@/components/ui/separator'
import { Field, FieldLabel } from '@/components/ui/field'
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
  const [pickerOpen, setPickerOpen] = useState(false)
  const [pickerAccount, setPickerAccount] = useState<AccountDTO | null>(null)
  const [pickerModels, setPickerModels] = useState<UpstreamModelOption[]>([])
  const [activeTaskId, setActiveTaskId] = useState<string | null>(null)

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
    setDetailSections([])
    try {
      const res = await apiFetch<{ account: AccountDTO; detail_sections: DetailSection[] }>(
        `/api/accounts/${acc.id}`,
      )
      setDetailAccount(res.account)
      setAliasDraft(res.account.alias || '')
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

  const remove = async (acc: AccountDTO) => {
    try {
      await apiFetch(`/api/accounts/${acc.id}`, { method: 'DELETE' })
      toast.success('已删除账号')
      setDetailAccount(null)
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '删除失败')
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

      <Card>
        <CardContent className="pt-6">
          {data.accounts.length === 0 ? (
            <Empty>
              <EmptyHeader>
                <EmptyTitle>暂无上游账号</EmptyTitle>
                <EmptyDescription>点击右上角「添加账号」，按插件向导完成 OAuth 授权或凭证导入。</EmptyDescription>
              </EmptyHeader>
            </Empty>
          ) : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="w-10">
                      <Checkbox
                        checked={selectedIds.length === data.accounts.length && data.accounts.length > 0}
                        onCheckedChange={(chk) =>
                          setSelectedIds(chk ? data.accounts.map((a) => a.id) : [])
                        }
                      />
                    </TableHead>
                    <TableHead>插件 / 账号</TableHead>
                    <TableHead>区域 / 类型</TableHead>
                    <TableHead>状态</TableHead>
                    <TableHead className="text-right">额度 / 并发</TableHead>
                    <TableHead>签到</TableHead>
                    <TableHead className="text-right">操作</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {data.accounts.map((a) => (
                    <TableRow key={a.id}>
                      <TableCell>
                        <Checkbox
                          checked={selectedIds.includes(a.id)}
                          onCheckedChange={(chk) =>
                            setSelectedIds((prev) =>
                              chk ? [...prev, a.id] : prev.filter((x) => x !== a.id),
                            )
                          }
                        />
                      </TableCell>
                      <TableCell>
                        <div className="flex flex-col">
                          <span className="font-medium">{a.alias || a.external_uid || a.id.slice(0, 8)}</span>
                          <span className="font-mono text-xs text-muted-foreground">{a.plugin_id}</span>
                        </div>
                      </TableCell>
                      <TableCell>
                        <div className="flex items-center gap-1.5">
                          <Badge variant="outline">{a.region}</Badge>
                          <Badge variant="secondary">{a.kind}</Badge>
                        </div>
                      </TableCell>
                      <TableCell>
                        {a.reauth_required ? (
                          <Badge variant="destructive">需重登</Badge>
                        ) : a.manual_disabled || !a.enabled ? (
                          <Badge variant="outline">已禁用</Badge>
                        ) : a.cooldown_remaining > 0 ? (
                          <Badge variant="outline" className="tabular-nums">冷却 {a.cooldown_remaining}s</Badge>
                        ) : (
                          <Badge variant="secondary">健康</Badge>
                        )}
                      </TableCell>
                      <TableCell className="text-right text-xs tabular-nums">
                        <div>{a.credits_remaining != null ? a.credits_remaining.toLocaleString() : '—'}</div>
                        <div className="text-muted-foreground">
                          并发 {a.active_requests}/{a.concurrency_limit || '∞'}
                        </div>
                      </TableCell>
                      <TableCell className="text-xs text-muted-foreground">
                        {a.last_checkin || '—'}
                      </TableCell>
                      <TableCell className="text-right">
                        <div className="flex items-center justify-end gap-1">
                          <Button variant="ghost" size="icon-sm" onClick={() => void openDetail(a)} aria-label="详情">
                            <EyeIcon />
                          </Button>
                          {a.reauth_required && (
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => { setReauthTarget(a); setWizardOpen(true) }}
                            >
                              <KeyRoundIcon data-icon="inline-start" />
                              重登
                            </Button>
                          )}
                          <Button variant="ghost" size="icon-sm" onClick={() => void remove(a)} aria-label="删除">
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
