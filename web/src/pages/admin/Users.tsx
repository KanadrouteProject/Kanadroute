import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  EyeIcon,
  EyeOffIcon,
  LayersIcon,
  PlusIcon,
  SearchIcon,
  Settings2Icon,
  Trash2Icon,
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
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Combobox } from '@/components/ui/combobox'
import { Field, FieldDescription, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from '@/components/ui/input-group'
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
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useAuth } from '@/context/auth'
import { useGroups } from '@/context/groups'
import { apiFetch } from '@/lib/api'
import { formatDateTime, formatUsd } from '@/lib/format'
import { useTransitionNavigate } from '@/lib/view-transition'
import type { UserDTO } from '@/types'

interface RedemptionDTO {
  id: string
  code: string
  name: string
  quota_micro: number
  status: string
  created_at: string | null
}

type QuotaMode = 'none' | 'delta' | 'set'

export function AdminUsersPage() {
  const { user: actor } = useAuth()
  const { groups, refreshGroups } = useGroups()
  const transitionNavigate = useTransitionNavigate()
  const isRoot = actor?.role === 'root'

  const [users, setUsers] = useState<UserDTO[]>([])
  const [codes, setCodes] = useState<RedemptionDTO[]>([])

  // Filters
  const [search, setSearch] = useState('')
  const [roleFilter, setRoleFilter] = useState('all')
  const [groupFilter, setGroupFilter] = useState('all')
  const [statusFilter, setStatusFilter] = useState('all')

  // Create user sheet
  const [createOpen, setCreateOpen] = useState(false)
  const [creating, setCreating] = useState(false)
  const [showCreatePwd, setShowCreatePwd] = useState(false)
  const [newUser, setNewUser] = useState({
    username: '',
    email: '',
    password: '',
    role: 'user',
    status: 'active',
    group_id: '',
    quotaUsd: '5',
  })

  // Edit existing user sheet
  const [editingUser, setEditingUser] = useState<UserDTO | null>(null)
  const [savingEdit, setSavingEdit] = useState(false)
  const [showEditPwd, setShowEditPwd] = useState(false)
  const [editForm, setEditForm] = useState({
    email: '',
    role: 'user',
    status: 'active',
    group_id: '',
    quotaMode: 'none' as QuotaMode,
    quotaUsd: '',
    quotaRemark: '',
    newPassword: '',
  })

  // Delete confirmation
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [deleting, setDeleting] = useState(false)

  // Redemption sheet
  const [codeOpen, setCodeOpen] = useState(false)
  const [creatingCodes, setCreatingCodes] = useState(false)
  const [newCode, setNewCode] = useState({ name: '活动额度', quotaUsd: '5', count: '5' })

  const load = useCallback(async () => {
    const [uRes, cRes] = await Promise.all([
      apiFetch<{ users: UserDTO[] }>('/api/admin/users'),
      apiFetch<{ codes: RedemptionDTO[] }>('/api/admin/redemptions'),
    ])
    setUsers(uRes.users)
    setCodes(cRes.codes)
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const defaultGroupId = useMemo(() => {
    const def = groups.find((g) => g.is_default) || groups[0]
    return def?.id ?? ''
  }, [groups])

  const groupOptions = useMemo(
    () =>
      groups.map((g) => ({
        value: g.id,
        label: `${g.name}${g.is_default ? '（默认）' : ''}`,
        description: `计费倍率 ×${g.multiplier} · ${g.allowed_models === null ? '全部模型' : `${g.allowed_models.length} 个模型`}`,
      })),
    [groups],
  )

  const roleOptions = useMemo(() => {
    const opts = [{ value: 'user', label: 'user（普通用户）' }]
    if (isRoot) {
      opts.push({ value: 'admin', label: 'admin（管理员）' })
      opts.push({ value: 'root', label: 'root（超级管理员）' })
    }
    return opts
  }, [isRoot])

  const filteredUsers = useMemo(() => {
    const q = search.trim().toLowerCase()
    return users.filter((u) => {
      if (roleFilter !== 'all' && u.role !== roleFilter) return false
      if (groupFilter !== 'all' && u.group_id !== groupFilter) return false
      if (statusFilter !== 'all' && u.status !== statusFilter) return false
      if (q) {
        return (
          u.username.toLowerCase().includes(q) ||
          (u.email || '').toLowerCase().includes(q) ||
          u.group_name.toLowerCase().includes(q)
        )
      }
      return true
    })
  }, [users, search, roleFilter, groupFilter, statusFilter])

  const openCreateUser = () => {
    setNewUser({
      username: '',
      email: '',
      password: '',
      role: 'user',
      status: 'active',
      group_id: defaultGroupId,
      quotaUsd: '5',
    })
    setShowCreatePwd(false)
    setCreateOpen(true)
  }

  const createUser = async (e: React.FormEvent) => {
    e.preventDefault()
    setCreating(true)
    try {
      await apiFetch('/api/admin/users', {
        method: 'POST',
        body: JSON.stringify({
          username: newUser.username.trim(),
          email: newUser.email.trim() || null,
          password: newUser.password,
          role: newUser.role,
          status: newUser.status,
          group_id: newUser.group_id || defaultGroupId || null,
          quota_micro: Math.round(Number(newUser.quotaUsd || 0) * 1_000_000),
        }),
      })
      toast.success('用户已创建')
      setCreateOpen(false)
      await Promise.all([load(), refreshGroups()])
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '创建失败')
    } finally {
      setCreating(false)
    }
  }

  const openEditUser = (u: UserDTO) => {
    setEditingUser(u)
    setShowEditPwd(false)
    setEditForm({
      email: u.email || '',
      role: u.role,
      status: u.status,
      group_id: u.group_id || defaultGroupId,
      quotaMode: 'none',
      quotaUsd: '',
      quotaRemark: '',
      newPassword: '',
    })
  }

  const saveEditUser = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!editingUser) return
    setSavingEdit(true)
    try {
      const payload: Record<string, unknown> = {
        email: editForm.email.trim(),
        status: editForm.status,
        group_id: editForm.group_id,
      }
      if (isRoot && editingUser.id !== actor?.id) {
        payload.role = editForm.role
      }
      if (editForm.newPassword) {
        payload.password = editForm.newPassword
      }
      if (editForm.quotaMode === 'delta' && editForm.quotaUsd.trim() !== '') {
        payload.quota_delta_micro = Math.round(Number(editForm.quotaUsd) * 1_000_000)
        payload.quota_remark = editForm.quotaRemark.trim() || '管理员增减额度'
      } else if (editForm.quotaMode === 'set' && editForm.quotaUsd.trim() !== '') {
        payload.quota_micro = Math.round(Number(editForm.quotaUsd) * 1_000_000)
        payload.quota_remark = editForm.quotaRemark.trim() || '管理员直接设定余额'
      }
      await apiFetch(`/api/admin/users/${editingUser.id}`, {
        method: 'PATCH',
        body: JSON.stringify(payload),
      })
      toast.success(`已保存用户「${editingUser.username}」配置`)
      setEditingUser(null)
      await Promise.all([load(), refreshGroups()])
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '保存失败')
    } finally {
      setSavingEdit(false)
    }
  }

  const confirmDeleteUser = async () => {
    if (!editingUser) return
    setDeleting(true)
    try {
      await apiFetch(`/api/admin/users/${editingUser.id}`, { method: 'DELETE' })
      toast.success(`已删除用户「${editingUser.username}」`)
      setDeleteOpen(false)
      setEditingUser(null)
      await Promise.all([load(), refreshGroups()])
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '删除失败')
    } finally {
      setDeleting(false)
    }
  }

  const topup = async (userId: string) => {
    try {
      await apiFetch(`/api/admin/users/${userId}`, {
        method: 'PATCH',
        body: JSON.stringify({ quota_delta_micro: 10_000_000, quota_remark: '管理员快捷充值 +$10' }),
      })
      toast.success('已充值 +$10')
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '充值失败')
    }
  }

  const createCodes = async (e: React.FormEvent) => {
    e.preventDefault()
    setCreatingCodes(true)
    try {
      const res = await apiFetch<{ codes: Array<{ code: string }> }>('/api/admin/redemptions', {
        method: 'POST',
        body: JSON.stringify({
          name: newCode.name,
          quota_micro: Math.round(Number(newCode.quotaUsd || 1) * 1_000_000),
          count: Number(newCode.count || 1),
        }),
      })
      toast.success(`已批量生成 ${res.codes.length} 个兑换码`)
      setCodeOpen(false)
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '生成失败')
    } finally {
      setCreatingCodes(false)
    }
  }

  const isEditingSelf = editingUser?.id === actor?.id
  const canDeleteEditing =
    !!editingUser && !isEditingSelf && (editingUser.role !== 'root' || isRoot)

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">用户管理</h1>
          <p className="text-sm text-muted-foreground">
            管理平台用户角色、状态、所属分组、余额额度、密码重置与批量兑换码
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={() => transitionNavigate('/admin/groups')}>
          <LayersIcon data-icon="inline-start" />
          管理分组与模型
        </Button>
      </div>

      <Tabs defaultValue="users" className="flex flex-col gap-4">
        <TabsList>
          <TabsTrigger value="users">用户列表 ({users.length})</TabsTrigger>
          <TabsTrigger value="codes">兑换码 ({codes.length})</TabsTrigger>
        </TabsList>

        <TabsContent value="users">
          <Card>
            <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <CardTitle className="text-base">账户清单</CardTitle>
              <Button size="sm" onClick={openCreateUser}>
                <PlusIcon data-icon="inline-start" />
                新建用户
              </Button>
            </CardHeader>
            <CardContent className="flex flex-col gap-4">
              <div className="flex flex-wrap items-center gap-2">
                <InputGroup className="w-64">
                  <InputGroupAddon>
                    <SearchIcon />
                  </InputGroupAddon>
                  <InputGroupInput
                    placeholder="搜索用户名或邮箱..."
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                  />
                </InputGroup>
                <Combobox
                  searchable={false}
                  value={roleFilter}
                  onValueChange={setRoleFilter}
                  className="w-36"
                  options={[
                    { value: 'all', label: '全部角色' },
                    { value: 'root', label: 'root' },
                    { value: 'admin', label: 'admin' },
                    { value: 'user', label: 'user' },
                  ]}
                />
                <Combobox
                  value={groupFilter}
                  onValueChange={setGroupFilter}
                  className="w-40"
                  options={[
                    { value: 'all', label: '全部分组' },
                    ...groups.map((g) => ({ value: g.id, label: g.name })),
                  ]}
                />
                <Combobox
                  searchable={false}
                  value={statusFilter}
                  onValueChange={setStatusFilter}
                  className="w-32"
                  options={[
                    { value: 'all', label: '全部状态' },
                    { value: 'active', label: '正常' },
                    { value: 'disabled', label: '已停用' },
                  ]}
                />
              </div>

              <div className="overflow-x-auto">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>用户</TableHead>
                      <TableHead>角色 / 状态</TableHead>
                      <TableHead>所属分组</TableHead>
                      <TableHead className="text-right">令牌</TableHead>
                      <TableHead className="text-right">可用余额</TableHead>
                      <TableHead className="text-right">已消耗</TableHead>
                      <TableHead>注册时间</TableHead>
                      <TableHead className="text-right">操作</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {filteredUsers.map((u) => (
                      <TableRow key={u.id}>
                        <TableCell>
                          <div className="flex flex-col gap-0.5">
                            <span className="font-medium">{u.username}</span>
                            <span className="text-xs text-muted-foreground">{u.email || '未绑定邮箱'}</span>
                          </div>
                        </TableCell>
                        <TableCell>
                          <div className="flex flex-wrap gap-1.5">
                            <Badge variant={u.role === 'root' ? 'default' : 'secondary'}>
                              {u.role}
                            </Badge>
                            <Badge variant={u.status === 'active' ? 'outline' : 'destructive'}>
                              {u.status === 'active' ? '正常' : '已停用'}
                            </Badge>
                          </div>
                        </TableCell>
                        <TableCell>
                          <div className="flex items-center gap-1.5">
                            <Badge variant="outline">{u.group_name}</Badge>
                            {u.group_multiplier !== undefined && (
                              <span className="text-xs text-muted-foreground tabular-nums">
                                ×{u.group_multiplier}
                              </span>
                            )}
                          </div>
                        </TableCell>
                        <TableCell className="text-right text-xs text-muted-foreground tabular-nums">
                          {u.active_token_count ?? 0}/{u.token_count ?? 0}
                        </TableCell>
                        <TableCell className="text-right font-mono text-xs tabular-nums">
                          {formatUsd(u.quota_micro)}
                        </TableCell>
                        <TableCell className="text-right font-mono text-xs text-muted-foreground tabular-nums">
                          {formatUsd(u.used_quota_micro)}
                        </TableCell>
                        <TableCell className="text-xs text-muted-foreground tabular-nums">
                          {formatDateTime(u.created_at)}
                        </TableCell>
                        <TableCell className="text-right">
                          <div className="flex items-center justify-end gap-1.5">
                            <Button variant="outline" size="sm" onClick={() => void topup(u.id)}>
                              +$10
                            </Button>
                            <Button variant="secondary" size="sm" onClick={() => openEditUser(u)}>
                              <Settings2Icon data-icon="inline-start" />
                              配置
                            </Button>
                          </div>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="codes">
          <Card>
            <CardHeader className="flex flex-row items-center justify-between">
              <CardTitle className="text-base">兑换码</CardTitle>
              <Button size="sm" onClick={() => setCodeOpen(true)}>
                <PlusIcon data-icon="inline-start" />
                批量生成
              </Button>
            </CardHeader>
            <CardContent>
              <div className="overflow-x-auto">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>兑换码</TableHead>
                      <TableHead>名称</TableHead>
                      <TableHead className="text-right">面额</TableHead>
                      <TableHead>状态</TableHead>
                      <TableHead>创建时间</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {codes.map((c) => (
                      <TableRow key={c.id}>
                        <TableCell className="font-mono text-xs">{c.code}</TableCell>
                        <TableCell className="text-xs">{c.name}</TableCell>
                        <TableCell className="text-right font-mono text-xs tabular-nums">
                          {formatUsd(c.quota_micro)}
                        </TableCell>
                        <TableCell>
                          <Badge variant={c.status === 'unused' ? 'secondary' : 'outline'}>
                            {c.status}
                          </Badge>
                        </TableCell>
                        <TableCell className="text-xs text-muted-foreground tabular-nums">
                          {formatDateTime(c.created_at)}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>

      {/* Create User Sheet */}
      <Sheet open={createOpen} onOpenChange={setCreateOpen}>
        <SheetContent className="flex flex-col">
          <SheetHeader>
            <SheetTitle>新建用户</SheetTitle>
            <SheetDescription>创建平台账户并详细配置邮箱、角色、分组、状态与初始额度。</SheetDescription>
          </SheetHeader>
          <form onSubmit={createUser} className="flex min-h-0 flex-1 flex-col">
            <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
              <FieldGroup>
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field>
                    <FieldLabel htmlFor="create-u-name">用户名</FieldLabel>
                    <Input
                      id="create-u-name"
                      autoCapitalize="none"
                      autoCorrect="off"
                      spellCheck={false}
                      value={newUser.username}
                      onChange={(e) => setNewUser((p) => ({ ...p, username: e.target.value }))}
                      required
                      minLength={2}
                    />
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="create-u-email">邮箱（可选）</FieldLabel>
                    <Input
                      id="create-u-email"
                      type="email"
                      spellCheck={false}
                      value={newUser.email}
                      onChange={(e) => setNewUser((p) => ({ ...p, email: e.target.value }))}
                      placeholder="user@example.com"
                    />
                  </Field>
                </div>
                <Field>
                  <FieldLabel htmlFor="create-u-pwd">初始密码</FieldLabel>
                  <InputGroup>
                    <InputGroupInput
                      id="create-u-pwd"
                      type={showCreatePwd ? 'text' : 'password'}
                      autoComplete="new-password"
                      value={newUser.password}
                      onChange={(e) => setNewUser((p) => ({ ...p, password: e.target.value }))}
                      required
                      minLength={6}
                    />
                    <InputGroupAddon align="inline-end">
                      <InputGroupButton
                        aria-label={showCreatePwd ? '隐藏密码' : '显示密码'}
                        onClick={() => setShowCreatePwd((v) => !v)}
                      >
                        {showCreatePwd ? <EyeOffIcon /> : <EyeIcon />}
                      </InputGroupButton>
                    </InputGroupAddon>
                  </InputGroup>
                </Field>
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field>
                    <FieldLabel>角色</FieldLabel>
                    <Combobox
                      searchable={false}
                      value={newUser.role}
                      onValueChange={(v) => setNewUser((p) => ({ ...p, role: v }))}
                      options={roleOptions}
                    />
                  </Field>
                  <Field>
                    <FieldLabel>账号状态</FieldLabel>
                    <Combobox
                      searchable={false}
                      value={newUser.status}
                      onValueChange={(v) => setNewUser((p) => ({ ...p, status: v }))}
                      options={[
                        { value: 'active', label: '正常（active）' },
                        { value: 'disabled', label: '停用（disabled）' },
                      ]}
                    />
                  </Field>
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field>
                    <FieldLabel>所属分组</FieldLabel>
                    <Combobox
                      value={newUser.group_id}
                      onValueChange={(v) => setNewUser((p) => ({ ...p, group_id: v }))}
                      options={groupOptions}
                      placeholder="选择用户分组..."
                    />
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="create-u-quota">初始额度 (USD)</FieldLabel>
                    <Input
                      id="create-u-quota"
                      type="number"
                      step="0.01"
                      value={newUser.quotaUsd}
                      onChange={(e) => setNewUser((p) => ({ ...p, quotaUsd: e.target.value }))}
                      className="tabular-nums"
                    />
                  </Field>
                </div>
              </FieldGroup>
            </div>
            <SheetFooter className="flex-row justify-end gap-2 border-t pt-3">
              <Button type="button" variant="outline" onClick={() => setCreateOpen(false)}>
                取消
              </Button>
              <Button type="submit" disabled={creating}>
                {creating && <Spinner data-icon="inline-start" />}
                创建用户
              </Button>
            </SheetFooter>
          </form>
        </SheetContent>
      </Sheet>

      {/* Edit Existing User Sheet */}
      <Sheet open={!!editingUser} onOpenChange={(open) => !open && setEditingUser(null)}>
        <SheetContent className="flex flex-col">
          <SheetHeader>
            <SheetTitle>配置用户 · {editingUser?.username}</SheetTitle>
            <SheetDescription>修改已有用户的邮箱、角色、状态、分组、余额额度与登录密码。</SheetDescription>
          </SheetHeader>
          {editingUser && (
            <form onSubmit={saveEditUser} className="flex min-h-0 flex-1 flex-col">
              <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
                <div className="mb-4 grid grid-cols-2 gap-3 rounded-lg border bg-muted/30 p-3 text-xs sm:grid-cols-4">
                  <div className="flex flex-col gap-0.5">
                    <span className="text-muted-foreground">当前余额</span>
                    <span className="font-mono font-medium tabular-nums">
                      {formatUsd(editingUser.quota_micro)}
                    </span>
                  </div>
                  <div className="flex flex-col gap-0.5">
                    <span className="text-muted-foreground">累计已消耗</span>
                    <span className="font-mono font-medium tabular-nums">
                      {formatUsd(editingUser.used_quota_micro)}
                    </span>
                  </div>
                  <div className="flex flex-col gap-0.5">
                    <span className="text-muted-foreground">API 令牌</span>
                    <span className="font-medium tabular-nums">
                      {editingUser.active_token_count ?? 0} / {editingUser.token_count ?? 0}
                    </span>
                  </div>
                  <div className="flex flex-col gap-0.5">
                    <span className="text-muted-foreground">注册时间</span>
                    <span className="truncate tabular-nums">
                      {formatDateTime(editingUser.created_at)}
                    </span>
                  </div>
                </div>

                <FieldGroup>
                  <Field>
                    <FieldLabel htmlFor="edit-u-email">邮箱</FieldLabel>
                    <Input
                      id="edit-u-email"
                      type="email"
                      spellCheck={false}
                      value={editForm.email}
                      onChange={(e) => setEditForm((p) => ({ ...p, email: e.target.value }))}
                      placeholder="留空表示清除邮箱"
                    />
                  </Field>
                  <div className="grid gap-4 sm:grid-cols-2">
                    <Field>
                      <FieldLabel>角色</FieldLabel>
                      <Combobox
                        searchable={false}
                        value={editForm.role}
                        disabled={!isRoot || isEditingSelf}
                        onValueChange={(v) => setEditForm((p) => ({ ...p, role: v }))}
                        options={[
                          { value: 'user', label: 'user（普通用户）' },
                          { value: 'admin', label: 'admin（管理员）' },
                          { value: 'root', label: 'root（超级管理员）' },
                        ]}
                      />
                      {(!isRoot || isEditingSelf) && (
                        <FieldDescription>
                          {isEditingSelf ? '不能修改当前登录账号的角色。' : '仅 Root 可变更用户角色。'}
                        </FieldDescription>
                      )}
                    </Field>
                    <Field>
                      <FieldLabel>账号状态</FieldLabel>
                      <Combobox
                        searchable={false}
                        value={editForm.status}
                        disabled={isEditingSelf}
                        onValueChange={(v) => setEditForm((p) => ({ ...p, status: v }))}
                        options={[
                          { value: 'active', label: '正常（active）' },
                          { value: 'disabled', label: '已停用（disabled）' },
                        ]}
                      />
                    </Field>
                  </div>
                  <Field>
                    <FieldLabel>所属分组</FieldLabel>
                    <Combobox
                      value={editForm.group_id}
                      onValueChange={(v) => setEditForm((p) => ({ ...p, group_id: v }))}
                      options={groupOptions}
                      placeholder="选择所属分组..."
                    />
                    <FieldDescription>
                      分组决定计费倍率以及该用户可访问的插件与模型白名单。
                    </FieldDescription>
                  </Field>

                  <div className="flex flex-col gap-3 rounded-lg border p-3.5">
                    <Field>
                      <FieldLabel>额度调整方式</FieldLabel>
                      <Combobox
                        searchable={false}
                        value={editForm.quotaMode}
                        onValueChange={(v) =>
                          setEditForm((p) => ({ ...p, quotaMode: v as QuotaMode }))
                        }
                        options={[
                          { value: 'none', label: '不调整当前余额' },
                          { value: 'delta', label: '增减额度（支持负数扣减）' },
                          { value: 'set', label: '直接设定目标余额' },
                        ]}
                      />
                    </Field>
                    {editForm.quotaMode !== 'none' && (
                      <div className="grid gap-3 sm:grid-cols-2">
                        <Field>
                          <FieldLabel htmlFor="edit-u-quota">
                            {editForm.quotaMode === 'delta' ? '增减金额 (USD)' : '目标余额 (USD)'}
                          </FieldLabel>
                          <Input
                            id="edit-u-quota"
                            type="number"
                            step="0.01"
                            value={editForm.quotaUsd}
                            onChange={(e) => setEditForm((p) => ({ ...p, quotaUsd: e.target.value }))}
                            placeholder={editForm.quotaMode === 'delta' ? '例如：10 或 -5' : '例如：20'}
                            className="tabular-nums"
                          />
                        </Field>
                        <Field>
                          <FieldLabel htmlFor="edit-u-remark">流水备注</FieldLabel>
                          <Input
                            id="edit-u-remark"
                            value={editForm.quotaRemark}
                            onChange={(e) => setEditForm((p) => ({ ...p, quotaRemark: e.target.value }))}
                            placeholder="写入账单流水的说明"
                          />
                        </Field>
                      </div>
                    )}
                  </div>

                  <Field>
                    <FieldLabel htmlFor="edit-u-pwd">重置登录密码（可选）</FieldLabel>
                    <InputGroup>
                      <InputGroupInput
                        id="edit-u-pwd"
                        type={showEditPwd ? 'text' : 'password'}
                        autoComplete="new-password"
                        value={editForm.newPassword}
                        onChange={(e) => setEditForm((p) => ({ ...p, newPassword: e.target.value }))}
                        placeholder="留空则保持原密码不变"
                        minLength={6}
                      />
                      <InputGroupAddon align="inline-end">
                        <InputGroupButton
                          aria-label={showEditPwd ? '隐藏新密码' : '显示新密码'}
                          onClick={() => setShowEditPwd((v) => !v)}
                        >
                          {showEditPwd ? <EyeOffIcon /> : <EyeIcon />}
                        </InputGroupButton>
                      </InputGroupAddon>
                    </InputGroup>
                  </Field>
                </FieldGroup>
              </div>
              <SheetFooter className="flex-row items-center justify-between gap-2 border-t pt-3">
                <div>
                  {canDeleteEditing && (
                    <Button
                      type="button"
                      variant="destructive"
                      onClick={() => setDeleteOpen(true)}
                    >
                      <Trash2Icon data-icon="inline-start" />
                      删除用户
                    </Button>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <Button type="button" variant="outline" onClick={() => setEditingUser(null)}>
                    取消
                  </Button>
                  <Button type="submit" disabled={savingEdit}>
                    {savingEdit && <Spinner data-icon="inline-start" />}
                    保存配置
                  </Button>
                </div>
              </SheetFooter>
            </form>
          )}
        </SheetContent>
      </Sheet>

      <AlertDialog open={deleteOpen} onOpenChange={setDeleteOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>确认删除用户「{editingUser?.username}」？</AlertDialogTitle>
            <AlertDialogDescription>
              删除后该用户的 API 令牌与会话将一并失效且不可恢复。
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>取消</AlertDialogCancel>
            <AlertDialogAction
              disabled={deleting}
              onClick={(e) => {
                e.preventDefault()
                void confirmDeleteUser()
              }}
            >
              {deleting && <Spinner data-icon="inline-start" />}
              确认删除
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      {/* Batch Redemption Codes Sheet */}
      <Sheet open={codeOpen} onOpenChange={setCodeOpen}>
        <SheetContent className="flex flex-col">
          <SheetHeader>
            <SheetTitle>批量生成兑换码</SheetTitle>
            <SheetDescription>生成的兑换码可在「钱包充值」中核销。</SheetDescription>
          </SheetHeader>
          <form onSubmit={createCodes} className="flex min-h-0 flex-1 flex-col">
            <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
              <FieldGroup>
                <Field>
                  <FieldLabel>批次名称</FieldLabel>
                  <Input
                    value={newCode.name}
                    onChange={(e) => setNewCode((p) => ({ ...p, name: e.target.value }))}
                  />
                </Field>
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field>
                    <FieldLabel>单码额度 (USD)</FieldLabel>
                    <Input
                      type="number"
                      step="0.1"
                      value={newCode.quotaUsd}
                      onChange={(e) => setNewCode((p) => ({ ...p, quotaUsd: e.target.value }))}
                    />
                  </Field>
                  <Field>
                    <FieldLabel>数量</FieldLabel>
                    <Input
                      type="number"
                      min="1"
                      max="200"
                      value={newCode.count}
                      onChange={(e) => setNewCode((p) => ({ ...p, count: e.target.value }))}
                    />
                  </Field>
                </div>
              </FieldGroup>
            </div>
            <SheetFooter className="flex-row justify-end gap-2 border-t pt-3">
              <Button type="button" variant="outline" onClick={() => setCodeOpen(false)}>
                取消
              </Button>
              <Button type="submit" disabled={creatingCodes}>
                {creatingCodes && <Spinner data-icon="inline-start" />}
                生成
              </Button>
            </SheetFooter>
          </form>
        </SheetContent>
      </Sheet>
    </div>
  )
}
