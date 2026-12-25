import { useCallback, useEffect, useMemo, useState } from 'react'
import { useParams } from 'react-router-dom'
import {
  CheckIcon,
  PlusIcon,
  RefreshCwIcon,
  SearchIcon,
  Settings2Icon,
  Trash2Icon,
  UsersIcon,
  XIcon,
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
  CardFooter,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Combobox } from '@/components/ui/combobox'
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import { Field, FieldDescription, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@/components/ui/input-group'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet'
import { Spinner } from '@/components/ui/spinner'
import { Switch } from '@/components/ui/switch'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { useGroups } from '@/context/groups'
import { apiFetch } from '@/lib/api'
import { formatCompact, formatDateTime, formatUsd } from '@/lib/format'
import { useTransitionNavigate } from '@/lib/view-transition'
import type {
  AdminCatalogModelDTO,
  GroupDTO,
  GroupDetailDTO,
  ModelSyncStatusDTO,
  PluginDTO,
} from '@/types'

function sameSet(a: string[] | null, b: string[] | null): boolean {
  if (a === null && b === null) return true
  if (a === null || b === null) return false
  if (a.length !== b.length) return false
  const sb = new Set(b)
  return a.every((x) => sb.has(x))
}

export function AdminGroupsPage() {
  const { groupId } = useParams<{ groupId?: string }>()
  const { groups, refreshGroups } = useGroups()
  const transitionNavigate = useTransitionNavigate()

  const [detail, setDetail] = useState<GroupDetailDTO | null>(null)
  const [loadingDetail, setLoadingDetail] = useState(false)
  const [catalog, setCatalog] = useState<AdminCatalogModelDTO[]>([])
  const [syncStatus, setSyncStatus] = useState<ModelSyncStatusDTO | null>(null)
  const [plugins, setPlugins] = useState<PluginDTO[]>([])
  const [syncingModels, setSyncingModels] = useState(false)

  // Draft model whitelist state
  const [whitelistEnabled, setWhitelistEnabled] = useState(false)
  const [draftModels, setDraftModels] = useState<string[]>([])
  const [manualModelId, setManualModelId] = useState('')
  const [quickPickId, setQuickPickId] = useState('')
  const [savingModels, setSavingModels] = useState(false)

  // Catalog filter
  const [search, setSearch] = useState('')
  const [pluginFilter, setPluginFilter] = useState('all')

  // Create / Edit Group Sheet
  const [sheetOpen, setSheetOpen] = useState(false)
  const [sheetMode, setSheetMode] = useState<'create' | 'edit'>('edit')
  const [savingGroup, setSavingGroup] = useState(false)
  const [groupForm, setGroupForm] = useState({
    name: '',
    description: '',
    multiplier: '1.0',
    is_default: false,
    limitPlugins: false,
    allowed_plugins: [] as string[],
  })

  // Delete confirmation AlertDialog
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [deleting, setDeleting] = useState(false)

  const loadCatalogAndPlugins = useCallback(async () => {
    try {
      const [cRes, pRes] = await Promise.all([
        apiFetch<{ models: AdminCatalogModelDTO[]; sync: ModelSyncStatusDTO }>(
          '/api/admin/models/catalog',
        ),
        apiFetch<{ plugins: PluginDTO[] }>('/api/plugins'),
      ])
      setCatalog(cRes.models)
      setSyncStatus(cRes.sync)
      setPlugins(pRes.plugins)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '加载热载入模型目录失败')
    }
  }, [])

  const loadGroupDetail = useCallback(async (id: string) => {
    setLoadingDetail(true)
    try {
      const res = await apiFetch<GroupDetailDTO>(`/api/admin/groups/${id}`)
      setDetail(res)
      const am = res.group.allowed_models
      setWhitelistEnabled(am !== null)
      setDraftModels(am ? [...am] : [])
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '加载分组详情失败')
      setDetail(null)
    } finally {
      setLoadingDetail(false)
    }
  }, [])

  useEffect(() => {
    void loadCatalogAndPlugins()
  }, [loadCatalogAndPlugins])

  useEffect(() => {
    if (!groupId && groups.length > 0) {
      const def = groups.find((g) => g.is_default) || groups[0]
      transitionNavigate(`/admin/groups/${def.id}`, { replace: true })
    }
  }, [groupId, groups, transitionNavigate])

  useEffect(() => {
    if (groupId) {
      void loadGroupDetail(groupId)
    }
  }, [groupId, loadGroupDetail])

  const group = detail?.group ?? null
  const members = detail?.members ?? []

  const draftValue: string[] | null = whitelistEnabled ? draftModels : null
  const isDirty = useMemo(() => {
    if (!group) return false
    return !sameSet(draftValue, group.allowed_models)
  }, [group, draftValue])

  const catalogByModelId = useMemo(() => {
    const map = new Map<string, AdminCatalogModelDTO>()
    for (const m of catalog) {
      if (!map.has(m.id)) map.set(m.id, m)
    }
    return map
  }, [catalog])

  const filteredCatalog = useMemo(() => {
    const q = search.trim().toLowerCase()
    return catalog.filter((m) => {
      if (pluginFilter !== 'all' && m.plugin_id !== pluginFilter) return false
      if (q) {
        return (
          m.id.toLowerCase().includes(q) ||
          m.display_name.toLowerCase().includes(q) ||
          m.plugin_id.toLowerCase().includes(q)
        )
      }
      return true
    })
  }, [catalog, pluginFilter, search])

  const quickPickOptions = useMemo(() => {
    const selectedSet = new Set(draftModels)
    return catalog
      .filter((m) => !selectedSet.has(m.id))
      .map((m) => ({
        value: m.id,
        label: m.id,
        description: `${m.display_name} · ${m.plugin_id}${m.region !== 'default' ? ` (${m.region.toUpperCase()})` : ''}`,
        keywords: [m.display_name, m.plugin_id, m.region],
      }))
  }, [catalog, draftModels])

  const pluginOptions = useMemo(() => {
    const set = new Set<string>()
    for (const m of catalog) set.add(m.plugin_id)
    for (const p of plugins) set.add(p.id)
    return [
      { value: 'all', label: '全部插件' },
      ...Array.from(set)
        .sort()
        .map((pid) => ({ value: pid, label: pid })),
    ]
  }, [catalog, plugins])

  const syncModels = async () => {
    setSyncingModels(true)
    try {
      const res = await apiFetch<{
        added: number
        removed: number
        total_models: number
        sync: ModelSyncStatusDTO
      }>('/api/admin/routes/sync?force=true', { method: 'POST' })
      toast.success(
        `同步完成：在线 ${res.total_models} 个（新增 ${res.added}，清理 ${res.removed}）`,
      )
      setSyncStatus(res.sync)
      await loadCatalogAndPlugins()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '拉取最新模型失败')
    } finally {
      setSyncingModels(false)
    }
  }

  const addModel = (id: string) => {
    const clean = id.trim()
    if (!clean) return
    setWhitelistEnabled(true)
    setDraftModels((prev) => (prev.includes(clean) ? prev : [...prev, clean]))
  }

  const removeModel = (id: string) => {
    setDraftModels((prev) => prev.filter((item) => item !== id))
  }

  const toggleModel = (id: string) => {
    setWhitelistEnabled(true)
    setDraftModels((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
    )
  }

  const selectAllFiltered = () => {
    setWhitelistEnabled(true)
    setDraftModels((prev) => {
      const next = new Set(prev)
      for (const m of filteredCatalog) next.add(m.id)
      return Array.from(next)
    })
  }

  const deselectAllFiltered = () => {
    const removeSet = new Set(filteredCatalog.map((m) => m.id))
    setDraftModels((prev) => prev.filter((id) => !removeSet.has(id)))
  }

  const saveModelConfig = async () => {
    if (!group) return
    setSavingModels(true)
    try {
      const res = await apiFetch<{ group: GroupDTO }>(`/api/admin/groups/${group.id}`, {
        method: 'PATCH',
        body: JSON.stringify({ allowed_models: whitelistEnabled ? draftModels : null }),
      })
      toast.success('分组模型配置已保存')
      setDetail((prev) => (prev ? { ...prev, group: res.group } : prev))
      setWhitelistEnabled(res.group.allowed_models !== null)
      setDraftModels(res.group.allowed_models ? [...res.group.allowed_models] : [])
      await refreshGroups()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '保存失败')
    } finally {
      setSavingModels(false)
    }
  }

  const resetDraft = () => {
    if (!group) return
    setWhitelistEnabled(group.allowed_models !== null)
    setDraftModels(group.allowed_models ? [...group.allowed_models] : [])
  }

  const openCreateSheet = () => {
    setSheetMode('create')
    setGroupForm({
      name: '',
      description: '',
      multiplier: '1.0',
      is_default: false,
      limitPlugins: false,
      allowed_plugins: [],
    })
    setSheetOpen(true)
  }

  const openEditSheet = () => {
    if (!group) return
    setSheetMode('edit')
    setGroupForm({
      name: group.name,
      description: group.description,
      multiplier: String(group.multiplier),
      is_default: group.is_default,
      limitPlugins: group.allowed_plugins !== null,
      allowed_plugins: group.allowed_plugins ? [...group.allowed_plugins] : [],
    })
    setSheetOpen(true)
  }

  const saveGroupMeta = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!groupForm.name.trim()) return
    setSavingGroup(true)
    try {
      const payload = {
        name: groupForm.name.trim(),
        description: groupForm.description.trim(),
        multiplier: Math.max(0, Number(groupForm.multiplier || 1.0)),
        is_default: groupForm.is_default,
        allowed_plugins: groupForm.limitPlugins ? groupForm.allowed_plugins : null,
      }
      if (sheetMode === 'create') {
        const created = await apiFetch<GroupDTO>('/api/admin/groups', {
          method: 'POST',
          body: JSON.stringify(payload),
        })
        toast.success(`分组「${created.name}」已创建`)
        setSheetOpen(false)
        await refreshGroups()
        transitionNavigate(`/admin/groups/${created.id}`)
      } else if (group) {
        const res = await apiFetch<{ group: GroupDTO }>(`/api/admin/groups/${group.id}`, {
          method: 'PATCH',
          body: JSON.stringify(payload),
        })
        toast.success('分组配置已更新')
        setDetail((prev) => (prev ? { ...prev, group: res.group } : prev))
        setSheetOpen(false)
        await refreshGroups()
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '保存分组失败')
    } finally {
      setSavingGroup(false)
    }
  }

  const confirmDeleteGroup = async () => {
    if (!group) return
    setDeleting(true)
    try {
      const res = await apiFetch<{ reassigned_users: number }>(
        `/api/admin/groups/${group.id}`,
        { method: 'DELETE' },
      )
      toast.success(
        res.reassigned_users > 0
          ? `已删除分组「${group.name}」，${res.reassigned_users} 名成员已迁入默认分组`
          : `已删除分组「${group.name}」`,
      )
      setDeleteOpen(false)
      setSheetOpen(false)
      const list = await refreshGroups()
      const next = list.find((g) => g.is_default) || list[0]
      if (next) {
        transitionNavigate(`/admin/groups/${next.id}`, { replace: true })
      } else {
        setDetail(null)
        transitionNavigate('/admin/groups', { replace: true })
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '删除失败')
    } finally {
      setDeleting(false)
    }
  }

  const toggleAllowedPlugin = (pid: string) => {
    setGroupForm((p) => ({
      ...p,
      allowed_plugins: p.allowed_plugins.includes(pid)
        ? p.allowed_plugins.filter((x) => x !== pid)
        : [...p.allowed_plugins, pid],
    }))
  }

  if (loadingDetail && !group) {
    return (
      <div className="flex flex-1 items-center justify-center py-20">
        <Spinner />
      </div>
    )
  }

  if (!group) {
    return (
      <div className="flex flex-col gap-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">分组模型配置</h1>
            <p className="text-sm text-muted-foreground">从左侧「分组列表」选择分组以管理倍率与可用模型</p>
          </div>
          <Button size="sm" onClick={openCreateSheet}>
            <PlusIcon data-icon="inline-start" />
            新建分组
          </Button>
        </div>
        <Card>
          <CardContent className="py-12">
            <Empty>
              <EmptyHeader>
                <EmptyTitle>未找到目标分组</EmptyTitle>
                <EmptyDescription>请在左侧「分组列表」中选择一个分组，或点击右上角新建分组。</EmptyDescription>
              </EmptyHeader>
            </Empty>
          </CardContent>
        </Card>
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="truncate text-2xl font-semibold tracking-tight">{group.name}</h1>
            {group.is_default && <Badge variant="secondary">默认分组</Badge>}
            <Badge variant="outline" className="tabular-nums">
              {group.multiplier === 0 ? '免费 ×0' : `倍率 ×${group.multiplier}`}
            </Badge>
            <Badge variant="outline" className="gap-1 tabular-nums">
              <UsersIcon className="size-3" />
              {group.member_count} 名成员
            </Badge>
          </div>
          <p className="text-sm text-muted-foreground">
            {group.description || '未填写分组说明 — 可在「分组配置」中编辑名称、说明、计费倍率与插件权限。'}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={syncingModels}
            onClick={() => void syncModels()}
          >
            {syncingModels ? (
              <Spinner data-icon="inline-start" />
            ) : (
              <RefreshCwIcon data-icon="inline-start" />
            )}
            {syncingModels ? '同步中...' : '拉取最新模型'}
          </Button>
          <Button variant="outline" size="sm" onClick={openEditSheet}>
            <Settings2Icon data-icon="inline-start" />
            分组配置
          </Button>
          <Button size="sm" onClick={openCreateSheet}>
            <PlusIcon data-icon="inline-start" />
            新建分组
          </Button>
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>模型权限模式</CardDescription>
            <CardTitle className="text-lg tabular-nums">
              {whitelistEnabled ? `白名单 · ${draftModels.length} 个` : '全部放行'}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            {whitelistEnabled ? '仅允许访问下方已添加的模型' : '自动跟随热载入目录全部模型'}
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>插件权限范围</CardDescription>
            <CardTitle className="text-lg tabular-nums">
              {group.allowed_plugins === null
                ? '全部插件'
                : `限选 ${group.allowed_plugins.length} 个`}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            {group.allowed_plugins === null
              ? '不受特定插件白名单限制'
              : group.allowed_plugins.join(', ') || '未允许任何插件'}
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>计费倍率</CardDescription>
            <CardTitle className="text-lg tabular-nums">×{group.multiplier}</CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            {group.multiplier === 0 ? '该分组调用按免费计费' : '按模型基准价乘以该倍率扣费'}
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>热载入模型池</CardDescription>
            <CardTitle className="text-lg tabular-nums">{catalog.length} 个在线</CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground tabular-nums">
            {syncStatus?.enabled
              ? `每 ${syncStatus.interval_minutes} 分钟自动拉取`
              : '定时拉取已关闭'}
            {syncStatus?.last_sync_at
              ? ` · 最近 ${formatDateTime(syncStatus.last_sync_at)}`
              : ''}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle className="text-base">为该分组添加与管理模型</CardTitle>
              <CardDescription>
                所有插件模型均为动态热载入，无默认写死模型。切换白名单模式并保存后立即生效。
              </CardDescription>
            </div>
            {isDirty && <Badge variant="secondary">有未保存更改</Badge>}
          </div>
        </CardHeader>
        <CardContent className="flex flex-col gap-5">
          <Field
            orientation="horizontal"
            className="items-center justify-between rounded-lg border p-3.5"
          >
            <div>
              <FieldLabel>启用模型白名单模式</FieldLabel>
              <FieldDescription>
                关闭时允许访问全部热载入模型；开启后仅允许访问下方列表中的模型。
              </FieldDescription>
            </div>
            <Switch
              checked={whitelistEnabled}
              onCheckedChange={setWhitelistEnabled}
            />
          </Field>

          {!whitelistEnabled ? (
            <Alert>
              <AlertTitle>当前分组允许使用全部热载入模型</AlertTitle>
              <AlertDescription>
                目前热载入目录共有 <span className="font-medium tabular-nums">{catalog.length}</span> 个模型
                {group.allowed_plugins !== null
                  ? `（同时受限于插件白名单：${group.allowed_plugins.join(', ') || '无'}）`
                  : ''}
                。如需精细为该分组指定可用模型，请开启上方「启用模型白名单模式」。
              </AlertDescription>
            </Alert>
          ) : (
            <div className="flex flex-col gap-5">
              <div className="flex flex-col gap-3 rounded-lg border p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-sm font-medium tabular-nums">
                    已添加至该分组的模型（{draftModels.length}）
                  </div>
                  {draftModels.length > 0 && (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setDraftModels([])}
                    >
                      清空全部
                    </Button>
                  )}
                </div>

                <div className="grid gap-3 md:grid-cols-2">
                  <Field>
                    <FieldLabel>从热载入目录快速添加</FieldLabel>
                    <Combobox
                      value={quickPickId}
                      onValueChange={(val) => {
                        addModel(val)
                        setQuickPickId('')
                      }}
                      options={quickPickOptions}
                      placeholder={
                        quickPickOptions.length > 0
                          ? '选择热载入模型立即添加...'
                          : catalog.length === 0
                            ? '当前暂无热载入模型'
                            : '全部在线模型均已添加'
                      }
                      searchPlaceholder="搜索模型 ID 或插件..."
                      emptyText="未找到可添加的模型"
                      disabled={quickPickOptions.length === 0}
                    />
                  </Field>
                  <Field>
                    <FieldLabel>手动添加模型 ID</FieldLabel>
                    <div className="flex gap-2">
                      <Input
                        value={manualModelId}
                        onChange={(e) => setManualModelId(e.target.value)}
                        placeholder="输入模型 ID，如 cn/deepseek-v4.1-flash"
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') {
                            e.preventDefault()
                            addModel(manualModelId)
                            setManualModelId('')
                          }
                        }}
                      />
                      <Button
                        type="button"
                        variant="outline"
                        disabled={!manualModelId.trim()}
                        onClick={() => {
                          addModel(manualModelId)
                          setManualModelId('')
                        }}
                      >
                        <PlusIcon data-icon="inline-start" />
                        添加
                      </Button>
                    </div>
                  </Field>
                </div>

                {draftModels.length === 0 ? (
                  <p className="py-2 text-xs text-muted-foreground">
                    白名单当前为空 — 保存后该分组将无法调用任何模型。请从上方或下方表格勾选添加。
                  </p>
                ) : (
                  <div className="flex flex-wrap gap-2">
                    {draftModels.map((mid) => {
                      const info = catalogByModelId.get(mid)
                      return (
                        <Badge
                          key={mid}
                          variant="secondary"
                          className="gap-1.5 py-1 pr-1.5 pl-2.5 font-mono text-xs"
                        >
                          <span>{mid}</span>
                          {info && (
                            <span className="font-sans text-[10px] text-muted-foreground">
                              {info.plugin_id}
                            </span>
                          )}
                          <button
                            type="button"
                            aria-label={`移除 ${mid}`}
                            onClick={() => removeModel(mid)}
                            className="rounded-sm p-0.5 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
                          >
                            <XIcon className="size-3" />
                          </button>
                        </Badge>
                      )
                    })}
                  </div>
                )}
              </div>

              <div className="flex flex-col gap-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <InputGroup className="w-64">
                      <InputGroupAddon>
                        <SearchIcon />
                      </InputGroupAddon>
                      <InputGroupInput
                        placeholder="搜索热载入模型..."
                        value={search}
                        onChange={(e) => setSearch(e.target.value)}
                      />
                    </InputGroup>
                    <Combobox
                      value={pluginFilter}
                      onValueChange={setPluginFilter}
                      options={pluginOptions}
                      placeholder="筛选插件"
                      className="w-44"
                    />
                  </div>
                  {filteredCatalog.length > 0 && (
                    <div className="flex items-center gap-2">
                      <Button variant="outline" size="sm" onClick={selectAllFiltered}>
                        全选当前筛选
                      </Button>
                      <Button variant="ghost" size="sm" onClick={deselectAllFiltered}>
                        取消当前筛选
                      </Button>
                    </div>
                  )}
                </div>

                {catalog.length === 0 ? (
                  <div className="rounded-lg border py-10">
                    <Empty>
                      <EmptyHeader>
                        <EmptyTitle>当前暂无热载入模型</EmptyTitle>
                        <EmptyDescription>
                          插件模型均为动态热载入，不含默认写死模型。请先在「上游账号池」添加可用账号，或点击上方「拉取最新模型」同步。
                        </EmptyDescription>
                      </EmptyHeader>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => transitionNavigate('/admin/accounts')}
                      >
                        前往上游账号池
                      </Button>
                    </Empty>
                  </div>
                ) : filteredCatalog.length === 0 ? (
                  <div className="rounded-lg border py-8 text-center text-xs text-muted-foreground">
                    没有匹配当前筛选条件的热载入模型。
                  </div>
                ) : (
                  <div className="overflow-x-auto rounded-lg border">
                    <Table>
                      <TableHeader>
                        <TableRow>
                          <TableHead className="w-10" />
                          <TableHead>模型 ID / 名称</TableHead>
                          <TableHead>插件 / 区域</TableHead>
                          <TableHead>能力</TableHead>
                          <TableHead className="text-right">上下文</TableHead>
                          <TableHead className="text-right">操作</TableHead>
                        </TableRow>
                      </TableHeader>
                      <TableBody>
                        {filteredCatalog.map((m) => {
                          const checked = draftModels.includes(m.id)
                          return (
                            <TableRow key={`${m.plugin_id}:${m.id}`}>
                              <TableCell>
                                <Checkbox
                                  checked={checked}
                                  onCheckedChange={() => toggleModel(m.id)}
                                  aria-label={`选择 ${m.id}`}
                                />
                              </TableCell>
                              <TableCell>
                                <div className="flex flex-col gap-0.5">
                                  <span className="font-mono text-xs font-medium">{m.id}</span>
                                  {m.display_name && m.display_name !== m.id && (
                                    <span className="text-xs text-muted-foreground">
                                      {m.display_name}
                                    </span>
                                  )}
                                </div>
                              </TableCell>
                              <TableCell>
                                <div className="flex flex-wrap gap-1">
                                  <Badge variant="outline">{m.plugin_id}</Badge>
                                  {m.region !== 'default' && (
                                    <Badge variant="secondary">{m.region.toUpperCase()}</Badge>
                                  )}
                                </div>
                              </TableCell>
                              <TableCell>
                                <div className="flex flex-wrap gap-1">
                                  {m.is_free_model && <Badge>免费</Badge>}
                                  {m.supports_reasoning && <Badge variant="secondary">推理</Badge>}
                                  {m.supports_vision && <Badge variant="secondary">视觉</Badge>}
                                  {m.supports_tools && <Badge variant="secondary">工具</Badge>}
                                </div>
                              </TableCell>
                              <TableCell className="text-right text-xs text-muted-foreground tabular-nums">
                                {m.context_window ? formatCompact(m.context_window) : '—'}
                              </TableCell>
                              <TableCell className="text-right">
                                <Button
                                  variant={checked ? 'secondary' : 'outline'}
                                  size="sm"
                                  onClick={() => toggleModel(m.id)}
                                >
                                  {checked && <CheckIcon data-icon="inline-start" />}
                                  {checked ? '已添加' : '添加'}
                                </Button>
                              </TableCell>
                            </TableRow>
                          )
                        })}
                      </TableBody>
                    </Table>
                  </div>
                )}
              </div>
            </div>
          )}
        </CardContent>
        <CardFooter className="flex flex-wrap items-center justify-between gap-2 border-t pt-4">
          <div className="text-xs text-muted-foreground">
            {isDirty ? '检测到未保存的模型权限更改。' : '当前显示与数据库配置一致。'}
          </div>
          <div className="flex items-center gap-2">
            <Button variant="outline" size="sm" disabled={!isDirty || savingModels} onClick={resetDraft}>
              还原更改
            </Button>
            <Button size="sm" disabled={!isDirty || savingModels} onClick={() => void saveModelConfig()}>
              {savingModels && <Spinner data-icon="inline-start" />}
              保存模型配置
            </Button>
          </div>
        </CardFooter>
      </Card>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between gap-2">
          <div>
            <CardTitle className="text-base">分组成员（{group.member_count}）</CardTitle>
            <CardDescription>可在「用户管理」中调整任意已有用户的所属分组。</CardDescription>
          </div>
          <Button variant="outline" size="sm" onClick={() => transitionNavigate('/admin/users')}>
            前往用户管理
          </Button>
        </CardHeader>
        <CardContent>
          {members.length === 0 ? (
            <p className="py-4 text-sm text-muted-foreground">当前分组暂无成员。</p>
          ) : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>用户名</TableHead>
                    <TableHead>邮箱</TableHead>
                    <TableHead>角色 / 状态</TableHead>
                    <TableHead className="text-right">余额</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {members.map((m) => (
                    <TableRow key={m.id}>
                      <TableCell className="font-medium">{m.username}</TableCell>
                      <TableCell className="text-xs text-muted-foreground">{m.email || '—'}</TableCell>
                      <TableCell>
                        <div className="flex gap-1.5">
                          <Badge variant={m.role === 'root' ? 'default' : 'secondary'}>{m.role}</Badge>
                          <Badge variant={m.status === 'active' ? 'outline' : 'destructive'}>
                            {m.status === 'active' ? '正常' : '已停用'}
                          </Badge>
                        </div>
                      </TableCell>
                      <TableCell className="text-right font-mono text-xs tabular-nums">
                        {formatUsd(m.quota_micro)}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </CardContent>
      </Card>

      <Sheet open={sheetOpen} onOpenChange={setSheetOpen}>
        <SheetContent className="flex flex-col">
          <SheetHeader>
            <SheetTitle>{sheetMode === 'create' ? '新建分组' : `配置分组 · ${group.name}`}</SheetTitle>
            <SheetDescription>设置分组名称、说明、计费倍率与允许访问的插件范围。</SheetDescription>
          </SheetHeader>
          <form onSubmit={saveGroupMeta} className="flex min-h-0 flex-1 flex-col">
            <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
              <FieldGroup>
                <Field>
                  <FieldLabel htmlFor="grp-edit-name">分组名称</FieldLabel>
                  <Input
                    id="grp-edit-name"
                    value={groupForm.name}
                    onChange={(e) => setGroupForm((p) => ({ ...p, name: e.target.value }))}
                    required
                  />
                </Field>
                <Field>
                  <FieldLabel htmlFor="grp-edit-desc">分组说明</FieldLabel>
                  <Input
                    id="grp-edit-desc"
                    value={groupForm.description}
                    onChange={(e) => setGroupForm((p) => ({ ...p, description: e.target.value }))}
                  />
                </Field>
                <Field>
                  <FieldLabel htmlFor="grp-edit-mult">计费倍率</FieldLabel>
                  <div className="flex flex-wrap items-center gap-2">
                    <Input
                      id="grp-edit-mult"
                      type="number"
                      step="0.05"
                      min="0"
                      max="100"
                      value={groupForm.multiplier}
                      onChange={(e) => setGroupForm((p) => ({ ...p, multiplier: e.target.value }))}
                      className="w-36 tabular-nums"
                    />
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => setGroupForm((p) => ({ ...p, multiplier: '0' }))}
                    >
                      免费 0
                    </Button>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => setGroupForm((p) => ({ ...p, multiplier: '0.8' }))}
                    >
                      八折 0.8
                    </Button>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => setGroupForm((p) => ({ ...p, multiplier: '1.0' }))}
                    >
                      原价 1.0
                    </Button>
                  </div>
                </Field>
                <Field
                  orientation="horizontal"
                  className="items-center justify-between rounded-lg border p-3"
                >
                  <div>
                    <FieldLabel>设为默认分组</FieldLabel>
                    <FieldDescription>新建用户未指定分组时将自动加入该分组。</FieldDescription>
                  </div>
                  <Switch
                    checked={groupForm.is_default}
                    onCheckedChange={(v) => setGroupForm((p) => ({ ...p, is_default: v }))}
                  />
                </Field>
                <Field
                  orientation="horizontal"
                  className="items-center justify-between rounded-lg border p-3"
                >
                  <div>
                    <FieldLabel>限制可用插件</FieldLabel>
                    <FieldDescription>开启后该分组仅可调用已勾选插件提供的模型。</FieldDescription>
                  </div>
                  <Switch
                    checked={groupForm.limitPlugins}
                    onCheckedChange={(v) => setGroupForm((p) => ({ ...p, limitPlugins: v }))}
                  />
                </Field>
                {groupForm.limitPlugins && (
                  <div className="grid gap-2 rounded-lg border p-3 sm:grid-cols-2">
                    {plugins.map((p) => {
                      const checked = groupForm.allowed_plugins.includes(p.id)
                      return (
                        <label
                          key={p.id}
                          className="flex cursor-pointer items-center gap-2 rounded-md border p-2.5 text-sm transition-colors hover:bg-muted/50"
                        >
                          <Checkbox
                            checked={checked}
                            onCheckedChange={() => toggleAllowedPlugin(p.id)}
                          />
                          <div className="min-w-0 flex-1">
                            <div className="truncate font-medium">{p.name}</div>
                            <div className="truncate font-mono text-xs text-muted-foreground">
                              {p.id}
                            </div>
                          </div>
                        </label>
                      )
                    })}
                    {plugins.length === 0 && (
                      <p className="text-xs text-muted-foreground">当前没有已安装插件。</p>
                    )}
                  </div>
                )}
              </FieldGroup>
            </div>
            <SheetFooter className="flex-row items-center justify-between gap-2 border-t pt-3">
              <div>
                {sheetMode === 'edit' && !group.is_default && (
                  <Button
                    type="button"
                    variant="destructive"
                    onClick={() => setDeleteOpen(true)}
                  >
                    <Trash2Icon data-icon="inline-start" />
                    删除分组
                  </Button>
                )}
              </div>
              <div className="flex items-center gap-2">
                <Button type="button" variant="outline" onClick={() => setSheetOpen(false)}>
                  取消
                </Button>
                <Button type="submit" disabled={savingGroup}>
                  {savingGroup && <Spinner data-icon="inline-start" />}
                  {sheetMode === 'create' ? '创建分组' : '保存配置'}
                </Button>
              </div>
            </SheetFooter>
          </form>
        </SheetContent>
      </Sheet>

      <AlertDialog open={deleteOpen} onOpenChange={setDeleteOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>确认删除分组「{group.name}」？</AlertDialogTitle>
            <AlertDialogDescription>
              删除后无法恢复。该分组下现有的 {group.member_count} 名用户将被自动迁移至默认分组。
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>取消</AlertDialogCancel>
            <AlertDialogAction
              disabled={deleting}
              onClick={(e) => {
                e.preventDefault()
                void confirmDeleteGroup()
              }}
            >
              {deleting && <Spinner data-icon="inline-start" />}
              确认删除
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
