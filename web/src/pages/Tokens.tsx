import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  CopyIcon,
  ExternalLinkIcon,
  KeyRoundIcon,
  PlusIcon,
  RefreshCwIcon,
  SearchIcon,
  Settings2Icon,
  Trash2Icon,
  XIcon,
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
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { CodeBlock, CodeBlockContent } from '@/components/ui/code-block'
import { Combobox } from '@/components/ui/combobox'
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import { Field, FieldDescription, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@/components/ui/input-group'
import { Progress } from '@/components/ui/progress'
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
import { Textarea } from '@/components/ui/textarea'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { useAuth } from '@/context/auth'
import { apiFetch } from '@/lib/api'
import { copyText } from '@/lib/clipboard'
import { formatDateTime, formatUsd } from '@/lib/format'
import { useTransitionNavigate } from '@/lib/view-transition'
import type { TokenDTO, TokenOptionsDTO } from '@/types'

const INHERIT_GROUP = '__inherit__'
type ExpiryPreset = 'never' | '1d' | '7d' | '30d' | '90d' | 'custom'

interface TokenFormState {
  name: string
  ownerUserId: string
  status: 'active' | 'disabled'
  groupId: string
  unlimitedQuota: boolean
  quotaUsd: string
  resetUsedQuota: boolean
  rpmLimit: string
  expiryPreset: ExpiryPreset
  customExpiry: string
  limitModels: boolean
  allowedModels: string[]
  manualModel: string
  allowedIpsText: string
  allowPinned: boolean
}

function emptyForm(ownerUserId: string): TokenFormState {
  return {
    name: '',
    ownerUserId,
    status: 'active',
    groupId: INHERIT_GROUP,
    unlimitedQuota: true,
    quotaUsd: '10',
    resetUsedQuota: false,
    rpmLimit: '',
    expiryPreset: 'never',
    customExpiry: '',
    limitModels: false,
    allowedModels: [],
    manualModel: '',
    allowedIpsText: '',
    allowPinned: false,
  }
}

function toDatetimeLocalValue(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function resolveExpiresAt(preset: ExpiryPreset, customValue: string): string | null {
  if (preset === 'never') return null
  if (preset === 'custom') {
    if (!customValue) return null
    const d = new Date(customValue)
    return Number.isNaN(d.getTime()) ? null : d.toISOString()
  }
  const days = preset === '1d' ? 1 : preset === '7d' ? 7 : preset === '30d' ? 30 : 90
  return new Date(Date.now() + days * 86_400_000).toISOString()
}

function parseIps(raw: string): string[] | null {
  const items = raw
    .split(/[\n,;]+/)
    .map((s) => s.trim())
    .filter(Boolean)
  return items.length > 0 ? Array.from(new Set(items)) : null
}

function tokenStatusMeta(t: TokenDTO): {
  label: string
  variant: 'default' | 'secondary' | 'outline' | 'destructive'
} {
  if (t.status === 'disabled') return { label: '已停用', variant: 'outline' }
  if (t.is_expired) return { label: '已过期', variant: 'destructive' }
  if (t.is_exhausted) return { label: '额度耗尽', variant: 'destructive' }
  return { label: '活跃', variant: 'secondary' }
}

export function TokensPage() {
  const { user } = useAuth()
  const transitionNavigate = useTransitionNavigate()
  const isAdmin = user?.role === 'admin' || user?.role === 'root'

  const [tokens, setTokens] = useState<TokenDTO[]>([])
  const [options, setOptions] = useState<TokenOptionsDTO | null>(null)
  const [loading, setLoading] = useState(true)

  // Filters
  const [scope, setScope] = useState<'all' | 'mine'>(isAdmin ? 'all' : 'mine')
  const [search, setSearch] = useState('')
  const [groupFilter, setGroupFilter] = useState('all')
  const [statusFilter, setStatusFilter] = useState('all')

  // Per-row busy states
  const [busyToggleId, setBusyToggleId] = useState<string | null>(null)
  const [busyRevealId, setBusyRevealId] = useState<string | null>(null)

  // Create / Edit sheet
  const [sheetOpen, setSheetOpen] = useState(false)
  const [sheetMode, setSheetMode] = useState<'create' | 'edit'>('create')
  const [editingToken, setEditingToken] = useState<TokenDTO | null>(null)
  const [form, setForm] = useState<TokenFormState>(() => emptyForm(user?.id || ''))
  const [quickModelPick, setQuickModelPick] = useState('')
  const [saving, setSaving] = useState(false)
  const [revealedKey, setRevealedKey] = useState<{ key: string; title: string } | null>(null)

  // Confirmations
  const [deleteTarget, setDeleteTarget] = useState<TokenDTO | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [rotateTarget, setRotateTarget] = useState<TokenDTO | null>(null)
  const [rotating, setRotating] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const showAll = isAdmin && scope === 'all'
      const [tRes, oRes] = await Promise.all([
        apiFetch<{ tokens: TokenDTO[] }>(`/api/tokens${showAll ? '?all_users=true' : ''}`),
        apiFetch<TokenOptionsDTO>('/api/tokens/options'),
      ])
      setTokens(tRes.tokens)
      setOptions(oRes)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '加载令牌失败')
    } finally {
      setLoading(false)
    }
  }, [isAdmin, scope])

  useEffect(() => {
    void load()
  }, [load])

  const filteredTokens = useMemo(() => {
    const q = search.trim().toLowerCase()
    return tokens.filter((t) => {
      if (groupFilter !== 'all') {
        if (t.effective_group_id !== groupFilter && t.group_id !== groupFilter) return false
      }
      if (statusFilter === 'active') {
        if (t.status !== 'active' || t.is_expired || t.is_exhausted) return false
      } else if (statusFilter === 'disabled') {
        if (t.status !== 'disabled') return false
      } else if (statusFilter === 'expired') {
        if (!t.is_expired) return false
      } else if (statusFilter === 'exhausted') {
        if (!t.is_exhausted) return false
      }
      if (q) {
        return (
          t.name.toLowerCase().includes(q) ||
          t.key_prefix.toLowerCase().includes(q) ||
          (t.owner_username || '').toLowerCase().includes(q) ||
          (t.effective_group_name || '').toLowerCase().includes(q)
        )
      }
      return true
    })
  }, [tokens, search, groupFilter, statusFilter])

  const stats = useMemo(() => {
    const total = tokens.length
    let active = 0
    let abnormal = 0
    let usedMicro = 0
    for (const t of tokens) {
      usedMicro += t.used_quota_micro
      if (t.status === 'active' && !t.is_expired && !t.is_exhausted) active += 1
      else abnormal += 1
    }
    return { total, active, abnormal, usedMicro }
  }, [tokens])

  const groupsMap = useMemo(() => {
    const m = new Map<string, TokenOptionsDTO['groups'][number]>()
    for (const g of options?.groups ?? []) m.set(g.id, g)
    return m
  }, [options])

  // Determine effective group preview inside the create/edit sheet
  const effectiveSheetGroup = useMemo(() => {
    if (form.groupId !== INHERIT_GROUP) {
      return groupsMap.get(form.groupId) ?? null
    }
    let ownerGid: string | null = null
    if (sheetMode === 'edit' && editingToken) {
      ownerGid = editingToken.owner_group_id ?? null
    } else if (isAdmin && options?.users.length) {
      const found = options.users.find((u) => u.id === form.ownerUserId)
      ownerGid = found?.group_id ?? user?.group_id ?? null
    } else {
      ownerGid = user?.group_id ?? null
    }
    if (ownerGid && groupsMap.has(ownerGid)) return groupsMap.get(ownerGid) ?? null
    return options?.groups.find((g) => g.is_default) ?? options?.groups[0] ?? null
  }, [form.groupId, form.ownerUserId, groupsMap, sheetMode, editingToken, isAdmin, options, user])

  const groupBindOptions = useMemo(() => {
    const list = [
      {
        value: INHERIT_GROUP,
        label: '跟随所属用户分组（默认）',
        description: '随用户所属分组变化自动生效',
      },
    ]
    for (const g of options?.groups ?? []) {
      list.push({
        value: g.id,
        label: `${g.name}${g.is_default ? '（默认）' : ''}`,
        description: `倍率 ×${g.multiplier} · ${g.allowed_models === null ? '全部热载入模型' : `白名单 ${g.allowed_models.length} 个`}`,
      })
    }
    return list
  }, [options])

  const ownerOptions = useMemo(
    () =>
      (options?.users ?? []).map((u) => ({
        value: u.id,
        label: `${u.username}（${u.role}）`,
        description: `当前分组：${u.group_name}`,
      })),
    [options],
  )

  // Candidate models for token-level narrowing, respecting the selected group's scope
  const candidateModelOptions = useMemo(() => {
    const selectedSet = new Set(form.allowedModels)
    const allowedPlugins = effectiveSheetGroup?.allowed_plugins ?? null
    const allowedModels = effectiveSheetGroup?.allowed_models ?? null
    const map = new Map<string, { value: string; label: string; description?: string }>()

    for (const m of options?.models ?? []) {
      if (allowedPlugins !== null && !allowedPlugins.includes(m.plugin_id)) continue
      if (allowedModels !== null && !allowedModels.includes(m.id)) continue
      if (selectedSet.has(m.id)) continue
      map.set(m.id, {
        value: m.id,
        label: m.id,
        description: `${m.display_name} · ${m.plugin_id}${m.is_free_model ? ' · 免费' : ''}`,
      })
    }
    // Include any manually configured group whitelist models even if currently offline
    if (allowedModels !== null) {
      for (const mid of allowedModels) {
        if (selectedSet.has(mid) || map.has(mid)) continue
        map.set(mid, {
          value: mid,
          label: mid,
          description: '分组白名单模型',
        })
      }
    }
    return Array.from(map.values())
  }, [options, effectiveSheetGroup, form.allowedModels])

  const openCreateSheet = () => {
    setSheetMode('create')
    setEditingToken(null)
    setRevealedKey(null)
    setQuickModelPick('')
    setForm(emptyForm(user?.id || ''))
    setSheetOpen(true)
  }

  const openEditSheet = (t: TokenDTO) => {
    setSheetMode('edit')
    setEditingToken(t)
    setRevealedKey(null)
    setQuickModelPick('')
    setForm({
      name: t.name,
      ownerUserId: t.user_id,
      status: t.status === 'disabled' ? 'disabled' : 'active',
      groupId: t.group_id || INHERIT_GROUP,
      unlimitedQuota: t.quota_limit_micro === null,
      quotaUsd: t.quota_limit_micro !== null ? String(t.quota_limit_micro / 1_000_000) : '10',
      resetUsedQuota: false,
      rpmLimit: t.rpm_limit !== null ? String(t.rpm_limit) : '',
      expiryPreset: t.expires_at ? 'custom' : 'never',
      customExpiry: t.expires_at ? toDatetimeLocalValue(t.expires_at) : '',
      limitModels: t.allowed_models !== null,
      allowedModels: t.allowed_models ? [...t.allowed_models] : [],
      manualModel: '',
      allowedIpsText: t.allowed_ips ? t.allowed_ips.join('\n') : '',
      allowPinned: t.allow_pinned_account,
    })
    setSheetOpen(true)
  }

  const addModelToForm = (raw: string) => {
    const mid = raw.trim()
    if (!mid) return
    setForm((prev) => ({
      ...prev,
      limitModels: true,
      allowedModels: prev.allowedModels.includes(mid)
        ? prev.allowedModels
        : [...prev.allowedModels, mid],
      manualModel: '',
    }))
  }

  const removeModelFromForm = (mid: string) => {
    setForm((prev) => ({
      ...prev,
      allowedModels: prev.allowedModels.filter((x) => x !== mid),
    }))
  }

  const submitForm = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!form.name.trim()) return
    setSaving(true)
    try {
      const quotaMicro = form.unlimitedQuota
        ? null
        : Math.max(0, Math.round(Number(form.quotaUsd || 0) * 1_000_000))
      const rpmVal = form.rpmLimit.trim() ? Math.max(1, Math.round(Number(form.rpmLimit))) : null
      const expiresAt = resolveExpiresAt(form.expiryPreset, form.customExpiry)
      const explicitGroupId = form.groupId === INHERIT_GROUP ? null : form.groupId
      const allowedModels = form.limitModels ? form.allowedModels : null
      const allowedIps = parseIps(form.allowedIpsText)

      if (sheetMode === 'create') {
        const res = await apiFetch<{ token: TokenDTO; key: string }>('/api/tokens', {
          method: 'POST',
          body: JSON.stringify({
            name: form.name.trim(),
            user_id: isAdmin && form.ownerUserId ? form.ownerUserId : undefined,
            group_id: explicitGroupId,
            quota_limit_micro: quotaMicro,
            rpm_limit: rpmVal,
            expires_at: expiresAt,
            allowed_models: allowedModels,
            allowed_ips: allowedIps,
            allow_pinned_account: isAdmin ? form.allowPinned : false,
          }),
        })
        toast.success('API 令牌已创建')
        setRevealedKey({ key: res.key, title: `已签发令牌「${res.token.name}」` })
        await load()
      } else if (editingToken) {
        await apiFetch<{ token: TokenDTO }>(`/api/tokens/${editingToken.id}`, {
          method: 'PATCH',
          body: JSON.stringify({
            name: form.name.trim(),
            status: form.status,
            group_id: explicitGroupId,
            quota_limit_micro: quotaMicro,
            rpm_limit: rpmVal,
            expires_at: expiresAt,
            allowed_models: allowedModels,
            allowed_ips: allowedIps,
            allow_pinned_account: isAdmin ? form.allowPinned : undefined,
            reset_used_quota: isAdmin ? form.resetUsedQuota : false,
          }),
        })
        toast.success(`已保存令牌「${form.name.trim()}」配置`)
        setSheetOpen(false)
        await load()
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '操作失败')
    } finally {
      setSaving(false)
    }
  }

  const revealCopy = async (id: string) => {
    setBusyRevealId(id)
    try {
      const res = await apiFetch<{ key: string }>(`/api/tokens/${id}/reveal`)
      const ok = await copyText(res.key)
      if (ok) {
        toast.success('完整密钥已复制到剪贴板')
      } else {
        setRevealedKey({ title: 'API 密钥明文', key: res.key })
        setSheetOpen(true)
        toast.info('浏览器限制了异步自动复制，已展示完整密钥供手动复制')
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '获取密钥失败')
    } finally {
      setBusyRevealId(null)
    }
  }

  const toggleStatus = async (tok: TokenDTO) => {
    setBusyToggleId(tok.id)
    try {
      const next = tok.status === 'active' ? 'disabled' : 'active'
      await apiFetch(`/api/tokens/${tok.id}`, {
        method: 'PATCH',
        body: JSON.stringify({ status: next }),
      })
      toast.success(next === 'active' ? '令牌已启用' : '令牌已停用')
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '更新状态失败')
    } finally {
      setBusyToggleId(null)
    }
  }

  const confirmDelete = async () => {
    if (!deleteTarget) return
    setDeleting(true)
    try {
      await apiFetch(`/api/tokens/${deleteTarget.id}`, { method: 'DELETE' })
      toast.success(`已删除令牌「${deleteTarget.name}」`)
      if (editingToken?.id === deleteTarget.id) setSheetOpen(false)
      setDeleteTarget(null)
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '删除失败')
    } finally {
      setDeleting(false)
    }
  }

  const confirmRotate = async () => {
    if (!rotateTarget) return
    setRotating(true)
    try {
      const res = await apiFetch<{ token: TokenDTO; key: string }>(
        `/api/tokens/${rotateTarget.id}/rotate`,
        { method: 'POST' },
      )
      toast.success('密钥已轮换，旧密钥立即失效')
      setEditingToken(res.token)
      setRevealedKey({ key: res.key, title: `已轮换令牌「${res.token.name}」密钥` })
      setRotateTarget(null)
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '轮换失败')
    } finally {
      setRotating(false)
    }
  }

  const origin = typeof window !== 'undefined' ? window.location.origin : 'http://127.0.0.1:8080'

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-col gap-1">
          <h1 className="text-2xl font-semibold tracking-tight">API 令牌</h1>
          <p className="text-sm text-muted-foreground">
            管理 <code className="font-mono text-xs">sk-kr-...</code> 密钥的分组绑定、额度限流、有效期、模型白名单与密钥轮换
          </p>
        </div>
        <Button onClick={openCreateSheet}>
          <PlusIcon data-icon="inline-start" />
          新建令牌
        </Button>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>令牌总数</CardDescription>
            <CardTitle className="text-2xl tabular-nums">{stats.total}</CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground tabular-nums">
            当前筛选显示 {filteredTokens.length} 条
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>活跃可用</CardDescription>
            <CardTitle className="text-2xl tabular-nums">{stats.active}</CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            状态正常且未过期、未耗尽
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>累计已消耗</CardDescription>
            <CardTitle className="text-2xl font-mono tabular-nums">
              {formatUsd(stats.usedMicro)}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            当前列表令牌用量汇总
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>停用 / 过期 / 耗尽</CardDescription>
            <CardTitle className="text-2xl tabular-nums">{stats.abnormal}</CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            可在操作列启用或进入配置调整
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle className="text-base">令牌清单</CardTitle>
            {isAdmin && (
              <ToggleGroup
                type="single"
                size="sm"
                variant="outline"
                value={scope}
                onValueChange={(v) => {
                  if (v === 'all' || v === 'mine') setScope(v)
                }}
              >
                <ToggleGroupItem value="all">全部用户</ToggleGroupItem>
                <ToggleGroupItem value="mine">仅我的</ToggleGroupItem>
              </ToggleGroup>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <InputGroup className="w-64">
              <InputGroupAddon>
                <SearchIcon />
              </InputGroupAddon>
              <InputGroupInput
                placeholder="搜索名称、前缀、用户或分组..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </InputGroup>
            <Combobox
              value={groupFilter}
              onValueChange={setGroupFilter}
              className="w-44"
              options={[
                { value: 'all', label: '全部分组' },
                ...(options?.groups ?? []).map((g) => ({
                  value: g.id,
                  label: `${g.name} (×${g.multiplier})`,
                })),
              ]}
            />
            <Combobox
              searchable={false}
              value={statusFilter}
              onValueChange={setStatusFilter}
              className="w-36"
              options={[
                { value: 'all', label: '全部状态' },
                { value: 'active', label: '活跃' },
                { value: 'disabled', label: '已停用' },
                { value: 'expired', label: '已过期' },
                { value: 'exhausted', label: '额度耗尽' },
              ]}
            />
          </div>
        </CardHeader>
        <CardContent>
          {loading ? (
            <div className="flex items-center justify-center py-12">
              <Spinner />
            </div>
          ) : filteredTokens.length === 0 ? (
            <Empty>
              <EmptyHeader>
                <EmptyTitle>{tokens.length === 0 ? '尚未创建令牌' : '没有匹配的令牌'}</EmptyTitle>
                <EmptyDescription>
                  {tokens.length === 0
                    ? '创建一个 sk-kr-... 令牌并绑定对应分组，即可接入 OpenAI SDK、Cursor 或 Claude Code。'
                    : '请尝试清空筛选条件或更换搜索关键词。'}
                </EmptyDescription>
              </EmptyHeader>
            </Empty>
          ) : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>令牌 / 前缀</TableHead>
                    <TableHead>绑定分组</TableHead>
                    <TableHead>已用 / 限额</TableHead>
                    <TableHead>访问范围</TableHead>
                    <TableHead>状态 / 有效期</TableHead>
                    <TableHead className="text-right">操作</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {filteredTokens.map((t) => {
                    const st = tokenStatusMeta(t)
                    const pct =
                      t.quota_limit_micro && t.quota_limit_micro > 0
                        ? Math.min(100, Math.round((t.used_quota_micro / t.quota_limit_micro) * 100))
                        : null
                    const isBusyToggle = busyToggleId === t.id
                    const isBusyReveal = busyRevealId === t.id
                    return (
                      <TableRow key={t.id}>
                        <TableCell>
                          <div className="flex flex-col gap-0.5">
                            <div className="flex items-center gap-1.5">
                              <span className="font-medium">{t.name}</span>
                              {scope === 'all' && t.owner_username && (
                                <Badge variant="outline" className="text-[10px]">
                                  {t.owner_username}
                                </Badge>
                              )}
                            </div>
                            <button
                              type="button"
                              onClick={() => void revealCopy(t.id)}
                              className="w-fit font-mono text-xs text-muted-foreground transition-colors hover:text-foreground"
                              title="点击复制完整密钥"
                            >
                              {t.key_prefix}
                            </button>
                          </div>
                        </TableCell>
                        <TableCell>
                          <div className="flex flex-col gap-0.5">
                            <div className="flex items-center gap-1.5">
                              <Badge variant={t.inherits_user_group ? 'outline' : 'secondary'}>
                                {t.effective_group_name}
                              </Badge>
                              <span className="text-xs text-muted-foreground tabular-nums">
                                ×{t.effective_group_multiplier}
                              </span>
                            </div>
                            <span className="text-[11px] text-muted-foreground">
                              {t.inherits_user_group ? '跟随用户' : '指定分组'}
                            </span>
                          </div>
                        </TableCell>
                        <TableCell>
                          <div className="flex min-w-32 flex-col gap-1">
                            <div className="flex items-center justify-between gap-2 text-xs tabular-nums">
                              <span className="font-mono">
                                {formatUsd(t.used_quota_micro)} /{' '}
                                {t.quota_limit_micro !== null ? formatUsd(t.quota_limit_micro) : '∞'}
                              </span>
                              {t.rpm_limit !== null && (
                                <Badge variant="outline" className="text-[10px] tabular-nums">
                                  {t.rpm_limit} RPM
                                </Badge>
                              )}
                            </div>
                            {pct !== null && <Progress value={pct} className="h-1.5" />}
                          </div>
                        </TableCell>
                        <TableCell>
                          <div className="flex flex-wrap gap-1">
                            <Badge variant="outline" className="text-xs">
                              {t.allowed_models === null
                                ? '跟随分组'
                                : `限定 ${t.allowed_models.length} 模型`}
                            </Badge>
                            {t.allowed_ips && t.allowed_ips.length > 0 && (
                              <Badge variant="outline" className="text-xs tabular-nums">
                                限定 {t.allowed_ips.length} IP
                              </Badge>
                            )}
                            {t.allow_pinned_account && (
                              <Badge variant="secondary" className="text-xs">
                                单号直连
                              </Badge>
                            )}
                          </div>
                        </TableCell>
                        <TableCell>
                          <div className="flex flex-col gap-0.5">
                            <Badge variant={st.variant} className="w-fit">
                              {st.label}
                            </Badge>
                            <span className="text-[11px] text-muted-foreground tabular-nums">
                              {t.expires_at ? `至 ${formatDateTime(t.expires_at)}` : '永不过期'}
                            </span>
                            {t.last_used_at && (
                              <span className="text-[11px] text-muted-foreground tabular-nums">
                                最近 {formatDateTime(t.last_used_at)}
                              </span>
                            )}
                          </div>
                        </TableCell>
                        <TableCell className="text-right">
                          <div className="flex items-center justify-end gap-1.5">
                            {isBusyToggle && <Spinner />}
                            <Switch
                              checked={t.status === 'active'}
                              disabled={isBusyToggle}
                              onCheckedChange={() => void toggleStatus(t)}
                              aria-label={t.status === 'active' ? '停用令牌' : '启用令牌'}
                            />
                            <Button
                              variant="ghost"
                              size="icon-sm"
                              disabled={isBusyReveal}
                              onClick={() => void revealCopy(t.id)}
                              aria-label="复制完整密钥"
                            >
                              {isBusyReveal ? <Spinner /> : <CopyIcon />}
                            </Button>
                            <Button variant="secondary" size="sm" onClick={() => openEditSheet(t)}>
                              <Settings2Icon data-icon="inline-start" />
                              配置
                            </Button>
                            <Button
                              variant="ghost"
                              size="icon-sm"
                              onClick={() => setDeleteTarget(t)}
                              aria-label="删除令牌"
                            >
                              <Trash2Icon />
                            </Button>
                          </div>
                        </TableCell>
                      </TableRow>
                    )
                  })}
                </TableBody>
              </Table>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Create / Edit Right-Side Sheet */}
      <Sheet open={sheetOpen} onOpenChange={setSheetOpen}>
        <SheetContent className="flex flex-col">
          <SheetHeader>
            <SheetTitle>
              {revealedKey
                ? revealedKey.title
                : sheetMode === 'create'
                  ? '新建 API 令牌'
                  : `配置令牌 · ${editingToken?.name}`}
            </SheetTitle>
            <SheetDescription>
              {revealedKey
                ? '请妥善保存完整密钥。之后仍可在令牌列表点击「复制完整密钥」重新获取（AES-256-GCM 加密存储）。'
                : '精细配置分组绑定、额度上限、RPM 限流、有效期、模型白名单与访问控制。'}
            </SheetDescription>
          </SheetHeader>

          {revealedKey ? (
            <>
              <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 py-4">
                <div className="flex flex-col gap-2 rounded-lg border bg-muted/30 p-4">
                  <div className="text-xs font-medium text-muted-foreground">完整 API 密钥</div>
                  <div className="font-mono text-sm break-all">{revealedKey.key}</div>
                  <div className="pt-1">
                    <Button
                      size="sm"
                      onClick={async () => {
                        const ok = await copyText(revealedKey.key)
                        if (ok) toast.success('已复制完整密钥')
                        else toast.error('自动复制失败，请手动选中上方密钥复制')
                      }}
                    >
                      <CopyIcon data-icon="inline-start" />
                      复制完整密钥
                    </Button>
                  </div>
                </div>
                <div className="flex flex-col gap-2">
                  <div className="text-xs font-medium text-muted-foreground">快速调用示例（OpenAI 兼容）</div>
                  <CodeBlock size="sm">
                    <CodeBlockContent wrap>{`curl ${origin}/v1/models \\
  -H "Authorization: Bearer ${revealedKey.key}"`}</CodeBlockContent>
                  </CodeBlock>
                </div>
              </div>
              <SheetFooter className="flex-row justify-end border-t pt-3">
                <Button
                  onClick={() => {
                    setRevealedKey(null)
                    setSheetOpen(false)
                  }}
                >
                  完成并关闭
                </Button>
              </SheetFooter>
            </>
          ) : (
            <form onSubmit={submitForm} className="flex min-h-0 flex-1 flex-col">
              <div className="flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto px-4 py-4">
                {/* 1. 基础信息 */}
                <div className="flex flex-col gap-3">
                  <div className="text-sm font-medium">基础信息</div>
                  {sheetMode === 'edit' && editingToken && (
                    <div className="grid grid-cols-2 gap-3 rounded-lg border bg-muted/30 p-3 text-xs sm:grid-cols-3">
                      <div className="flex flex-col gap-0.5">
                        <span className="text-muted-foreground">密钥前缀</span>
                        <span className="font-mono font-medium">{editingToken.key_prefix}</span>
                      </div>
                      <div className="flex flex-col gap-0.5">
                        <span className="text-muted-foreground">累计已用</span>
                        <span className="font-mono font-medium tabular-nums">
                          {formatUsd(editingToken.used_quota_micro)}
                        </span>
                      </div>
                      <div className="flex flex-col gap-0.5">
                        <span className="text-muted-foreground">最近使用</span>
                        <span className="truncate tabular-nums">
                          {formatDateTime(editingToken.last_used_at)}
                        </span>
                      </div>
                      <div className="col-span-2 flex flex-wrap items-center gap-2 pt-1 sm:col-span-3">
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={busyRevealId === editingToken.id}
                          onClick={() => void revealCopy(editingToken.id)}
                        >
                          {busyRevealId === editingToken.id ? (
                            <Spinner data-icon="inline-start" />
                          ) : (
                            <CopyIcon data-icon="inline-start" />
                          )}
                          复制密钥
                        </Button>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() => setRotateTarget(editingToken)}
                        >
                          <RefreshCwIcon data-icon="inline-start" />
                          轮换密钥
                        </Button>
                      </div>
                    </div>
                  )}

                  <FieldGroup>
                    <Field>
                      <FieldLabel htmlFor="tok-name">令牌名称</FieldLabel>
                      <Input
                        id="tok-name"
                        value={form.name}
                        onChange={(e) => setForm((p) => ({ ...p, name: e.target.value }))}
                        placeholder="例如：Cursor 个人开发 / 生产网关"
                        required
                      />
                    </Field>
                    <div className="grid gap-4 sm:grid-cols-2">
                      {sheetMode === 'create' && isAdmin && ownerOptions.length > 0 && (
                        <Field>
                          <FieldLabel>归属用户</FieldLabel>
                          <Combobox
                            value={form.ownerUserId}
                            onValueChange={(v) => setForm((p) => ({ ...p, ownerUserId: v }))}
                            options={ownerOptions}
                            placeholder="选择归属用户..."
                          />
                        </Field>
                      )}
                      {sheetMode === 'edit' && (
                        <Field>
                          <FieldLabel>令牌状态</FieldLabel>
                          <Combobox
                            searchable={false}
                            value={form.status}
                            onValueChange={(v) =>
                              setForm((p) => ({ ...p, status: v as 'active' | 'disabled' }))
                            }
                            options={[
                              { value: 'active', label: '活跃（active）' },
                              { value: 'disabled', label: '已停用（disabled）' },
                            ]}
                          />
                        </Field>
                      )}
                    </div>
                  </FieldGroup>
                </div>

                {/* 2. 分组绑定 */}
                <div className="flex flex-col gap-3 rounded-lg border p-4">
                  <div className="flex items-center justify-between gap-2">
                    <div className="text-sm font-medium">分组绑定与策略</div>
                    {isAdmin && effectiveSheetGroup && (
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        onClick={() => {
                          setSheetOpen(false)
                          transitionNavigate(`/admin/groups/${effectiveSheetGroup.id}`)
                        }}
                      >
                        <ExternalLinkIcon data-icon="inline-start" />
                        编辑该分组模型
                      </Button>
                    )}
                  </div>
                  <Field>
                    <FieldLabel>绑定分组</FieldLabel>
                    <Combobox
                      value={form.groupId}
                      onValueChange={(v) => setForm((p) => ({ ...p, groupId: v }))}
                      options={groupBindOptions}
                      placeholder="选择要绑定的分组..."
                      searchPlaceholder="搜索分组名称..."
                      disabled={!options?.can_select_any_group && groupBindOptions.length <= 2}
                    />
                    <FieldDescription>
                      {options?.can_select_any_group
                        ? '令牌的计费倍率、可用插件与模型权限将严格按所绑定的分组执行。'
                        : '普通用户仅可继承或选择自身所属分组。'}
                    </FieldDescription>
                  </Field>

                  {effectiveSheetGroup && (
                    <div className="grid gap-3 rounded-md border bg-muted/30 p-3 text-xs sm:grid-cols-3">
                      <div className="flex flex-col gap-0.5">
                        <span className="text-muted-foreground">当前生效分组</span>
                        <span className="font-medium">
                          {effectiveSheetGroup.name}
                          {effectiveSheetGroup.is_default ? '（默认）' : ''}
                        </span>
                      </div>
                      <div className="flex flex-col gap-0.5">
                        <span className="text-muted-foreground">计费倍率</span>
                        <span className="font-mono font-medium tabular-nums">
                          ×{effectiveSheetGroup.multiplier}
                          {effectiveSheetGroup.multiplier === 0 ? '（免费）' : ''}
                        </span>
                      </div>
                      <div className="flex flex-col gap-0.5">
                        <span className="text-muted-foreground">分组模型权限</span>
                        <span className="font-medium tabular-nums">
                          {effectiveSheetGroup.allowed_models === null
                            ? '全部热载入模型'
                            : `白名单 ${effectiveSheetGroup.allowed_models.length} 个`}
                        </span>
                      </div>
                    </div>
                  )}
                </div>

                {/* 3. 额度、限流与有效期 */}
                <div className="flex flex-col gap-3 rounded-lg border p-4">
                  <div className="text-sm font-medium">额度、速率与有效期</div>
                  <Field orientation="horizontal" className="items-center justify-between gap-3">
                    <div>
                      <FieldLabel>不限制令牌额度</FieldLabel>
                      <FieldDescription>关闭后仅允许消耗至下方设定的 USD 上限。</FieldDescription>
                    </div>
                    <Switch
                      checked={form.unlimitedQuota}
                      onCheckedChange={(v) => setForm((p) => ({ ...p, unlimitedQuota: v }))}
                    />
                  </Field>
                  {!form.unlimitedQuota && (
                    <Field>
                      <FieldLabel htmlFor="tok-quota">额度上限 (USD)</FieldLabel>
                      <div className="flex flex-wrap items-center gap-2">
                        <Input
                          id="tok-quota"
                          type="number"
                          step="0.01"
                          min="0"
                          value={form.quotaUsd}
                          onChange={(e) => setForm((p) => ({ ...p, quotaUsd: e.target.value }))}
                          className="w-36 tabular-nums"
                        />
                        {['1', '5', '10', '50'].map((val) => (
                          <Button
                            key={val}
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() => setForm((p) => ({ ...p, quotaUsd: val }))}
                          >
                            ${val}
                          </Button>
                        ))}
                      </div>
                    </Field>
                  )}
                  {sheetMode === 'edit' && isAdmin && (
                    <Field
                      orientation="horizontal"
                      className="items-center justify-between rounded-md border bg-muted/20 p-2.5"
                    >
                      <div>
                        <FieldLabel>保存时清零已用额度</FieldLabel>
                        <FieldDescription>若令牌因额度耗尽被锁定，将同步恢复为活跃。</FieldDescription>
                      </div>
                      <Switch
                        checked={form.resetUsedQuota}
                        onCheckedChange={(v) => setForm((p) => ({ ...p, resetUsedQuota: v }))}
                      />
                    </Field>
                  )}

                  <div className="grid gap-4 sm:grid-cols-2">
                    <Field>
                      <FieldLabel htmlFor="tok-rpm">RPM 限流（可选）</FieldLabel>
                      <Input
                        id="tok-rpm"
                        type="number"
                        min="1"
                        max="100000"
                        value={form.rpmLimit}
                        onChange={(e) => setForm((p) => ({ ...p, rpmLimit: e.target.value }))}
                        placeholder="留空不限"
                        className="tabular-nums"
                      />
                    </Field>
                    <Field>
                      <FieldLabel>有效期策略</FieldLabel>
                      <Combobox
                        searchable={false}
                        value={form.expiryPreset}
                        onValueChange={(v) =>
                          setForm((p) => ({ ...p, expiryPreset: v as ExpiryPreset }))
                        }
                        options={[
                          { value: 'never', label: '永不过期' },
                          { value: '1d', label: '1 天后过期' },
                          { value: '7d', label: '7 天后过期' },
                          { value: '30d', label: '30 天后过期' },
                          { value: '90d', label: '90 天后过期' },
                          { value: 'custom', label: '自定义到期时间' },
                        ]}
                      />
                    </Field>
                  </div>
                  {form.expiryPreset === 'custom' && (
                    <Field>
                      <FieldLabel htmlFor="tok-exp-custom">到期时间</FieldLabel>
                      <Input
                        id="tok-exp-custom"
                        type="datetime-local"
                        value={form.customExpiry}
                        onChange={(e) => setForm((p) => ({ ...p, customExpiry: e.target.value }))}
                        required
                      />
                    </Field>
                  )}
                </div>

                {/* 4. 令牌级模型白名单 */}
                <div className="flex flex-col gap-3 rounded-lg border p-4">
                  <Field orientation="horizontal" className="items-center justify-between gap-3">
                    <div>
                      <FieldLabel>进一步限制该令牌可用模型</FieldLabel>
                      <FieldDescription>关闭时完全跟随所绑定分组的模型权限。</FieldDescription>
                    </div>
                    <Switch
                      checked={form.limitModels}
                      onCheckedChange={(v) => setForm((p) => ({ ...p, limitModels: v }))}
                    />
                  </Field>
                  {form.limitModels && (
                    <div className="flex flex-col gap-3">
                      <div className="grid gap-3 sm:grid-cols-2">
                        <Field>
                          <FieldLabel>从当前分组可选模型添加</FieldLabel>
                          <Combobox
                            value={quickModelPick}
                            onValueChange={(val) => {
                              addModelToForm(val)
                              setQuickModelPick('')
                            }}
                            options={candidateModelOptions}
                            placeholder={
                              candidateModelOptions.length > 0
                                ? '选择模型添加...'
                                : '当前无可选热载入模型'
                            }
                            emptyText="未找到匹配模型"
                            disabled={candidateModelOptions.length === 0}
                          />
                        </Field>
                        <Field>
                          <FieldLabel>手动添加模型 ID</FieldLabel>
                          <div className="flex gap-2">
                            <Input
                              value={form.manualModel}
                              onChange={(e) =>
                                setForm((p) => ({ ...p, manualModel: e.target.value }))
                              }
                              placeholder="如 custom/model-id"
                              onKeyDown={(e) => {
                                if (e.key === 'Enter') {
                                  e.preventDefault()
                                  addModelToForm(form.manualModel)
                                }
                              }}
                            />
                            <Button
                              type="button"
                              variant="outline"
                              disabled={!form.manualModel.trim()}
                              onClick={() => addModelToForm(form.manualModel)}
                            >
                              添加
                            </Button>
                          </div>
                        </Field>
                      </div>

                      {form.allowedModels.length === 0 ? (
                        <p className="text-xs text-muted-foreground">
                          白名单为空 — 保存后该令牌将无法调用任何模型。
                        </p>
                      ) : (
                        <div className="flex flex-wrap items-center gap-1.5">
                          {form.allowedModels.map((mid) => (
                            <Badge
                              key={mid}
                              variant="secondary"
                              className="gap-1 py-1 pr-1 pl-2 font-mono text-xs"
                            >
                              <span>{mid}</span>
                              <button
                                type="button"
                                aria-label={`移除 ${mid}`}
                                onClick={() => removeModelFromForm(mid)}
                                className="rounded-sm p-0.5 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
                              >
                                <XIcon className="size-3" />
                              </button>
                            </Badge>
                          ))}
                          <Button
                            type="button"
                            variant="ghost"
                            size="sm"
                            onClick={() => setForm((p) => ({ ...p, allowedModels: [] }))}
                          >
                            清空
                          </Button>
                        </div>
                      )}
                    </div>
                  )}
                </div>

                {/* 5. 安全与高级路由 */}
                <div className="flex flex-col gap-3 rounded-lg border p-4">
                  <div className="text-sm font-medium">安全与高级路由</div>
                  <Field>
                    <FieldLabel htmlFor="tok-ips">IP 白名单（可选）</FieldLabel>
                    <Textarea
                      id="tok-ips"
                      rows={3}
                      value={form.allowedIpsText}
                      onChange={(e) => setForm((p) => ({ ...p, allowedIpsText: e.target.value }))}
                      placeholder={'每行或逗号分隔一个 IP，例如：\n127.0.0.1\n10.0.0.5'}
                      className="font-mono text-xs"
                    />
                    <FieldDescription>留空表示不限制来源 IP。</FieldDescription>
                  </Field>
                  {isAdmin && (
                    <Field
                      orientation="horizontal"
                      className="items-center justify-between rounded-md border p-3"
                    >
                      <div>
                        <FieldLabel htmlFor="tok-pin">允许单账号直连 (/v1/a/*)</FieldLabel>
                        <FieldDescription>
                          供 9Router 等外部聚合器精准路由到指定上游账号。
                        </FieldDescription>
                      </div>
                      <Switch
                        id="tok-pin"
                        checked={form.allowPinned}
                        onCheckedChange={(v) => setForm((p) => ({ ...p, allowPinned: v }))}
                      />
                    </Field>
                  )}
                </div>
              </div>

              <SheetFooter className="flex-row items-center justify-between gap-2 border-t pt-3">
                <div>
                  {sheetMode === 'edit' && editingToken && (
                    <Button
                      type="button"
                      variant="destructive"
                      onClick={() => setDeleteTarget(editingToken)}
                    >
                      <Trash2Icon data-icon="inline-start" />
                      删除令牌
                    </Button>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <Button type="button" variant="outline" onClick={() => setSheetOpen(false)}>
                    取消
                  </Button>
                  <Button type="submit" disabled={saving}>
                    {saving && <Spinner data-icon="inline-start" />}
                    {sheetMode === 'create' ? (
                      <>
                        <KeyRoundIcon data-icon="inline-start" />
                        签发令牌
                      </>
                    ) : (
                      '保存配置'
                    )}
                  </Button>
                </div>
              </SheetFooter>
            </form>
          )}
        </SheetContent>
      </Sheet>

      {/* Delete Confirmation */}
      <AlertDialog open={!!deleteTarget} onOpenChange={(o) => !o && setDeleteTarget(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>确认删除令牌「{deleteTarget?.name}」？</AlertDialogTitle>
            <AlertDialogDescription>
              删除后使用该密钥的所有客户端请求将立即返回 401，且操作不可恢复。
            </AlertDialogDescription>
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

      {/* Rotate Key Confirmation */}
      <AlertDialog open={!!rotateTarget} onOpenChange={(o) => !o && setRotateTarget(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>确认轮换令牌「{rotateTarget?.name}」的密钥？</AlertDialogTitle>
            <AlertDialogDescription>
              轮换将生成全新密钥，同时保留分组、额度、模型白名单与有效期配置；原密钥将立即失效。
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>取消</AlertDialogCancel>
            <AlertDialogAction
              disabled={rotating}
              onClick={(e) => {
                e.preventDefault()
                void confirmRotate()
              }}
            >
              {rotating && <Spinner data-icon="inline-start" />}
              确认轮换
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
