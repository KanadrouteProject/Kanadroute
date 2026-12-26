import { useEffect, useState } from 'react'
import { KeyRoundIcon, PlusIcon, RefreshCwIcon, Trash2Icon } from 'lucide-react'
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
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import { Field, FieldDescription, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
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
import { useInstances } from '@/context/instances'
import { apiFetch } from '@/lib/api'
import { copyText } from '@/lib/clipboard'
import { formatDateTime } from '@/lib/format'
import type { InstanceApiKeyDTO, RemoteInstanceDTO } from '@/types'

function keyStatusLabel(status: string): string {
  if (status === 'active') return '有效'
  if (status === 'revoked') return '已吊销'
  if (status === 'expired') return '已过期'
  return status
}

function remoteStatusLabel(status: string): string {
  if (status === 'online') return '在线'
  if (status === 'offline') return '离线'
  if (status === 'auth_failed') return '密钥无效'
  return '未检测'
}

function remoteStatusVariant(status: string): 'secondary' | 'outline' | 'destructive' {
  if (status === 'online') return 'secondary'
  if (status === 'offline' || status === 'auth_failed') return 'destructive'
  return 'outline'
}

export function InstanceSettingsPanel() {
  const { refreshInstances } = useInstances()
  const [keys, setKeys] = useState<InstanceApiKeyDTO[]>([])
  const [remotes, setRemotes] = useState<RemoteInstanceDTO[]>([])
  const [loading, setLoading] = useState(true)

  const [keySheetOpen, setKeySheetOpen] = useState(false)
  const [keyName, setKeyName] = useState('')
  const [keyExpiry, setKeyExpiry] = useState('')
  const [creatingKey, setCreatingKey] = useState(false)
  const [revealedSecret, setRevealedSecret] = useState<string | null>(null)
  const [revokeTarget, setRevokeTarget] = useState<InstanceApiKeyDTO | null>(null)
  const [revoking, setRevoking] = useState(false)

  const [remoteSheetOpen, setRemoteSheetOpen] = useState(false)
  const [editingRemote, setEditingRemote] = useState<RemoteInstanceDTO | null>(null)
  const [remoteForm, setRemoteForm] = useState({ name: '', base_url: '', api_key: '' })
  const [savingRemote, setSavingRemote] = useState(false)
  const [checkingId, setCheckingId] = useState<string | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<RemoteInstanceDTO | null>(null)
  const [deleting, setDeleting] = useState(false)

  const load = async () => {
    setLoading(true)
    try {
      const [keyRes, remoteRes] = await Promise.all([
        apiFetch<{ keys: InstanceApiKeyDTO[] }>('/api/instance/keys'),
        apiFetch<{ remotes: RemoteInstanceDTO[] }>('/api/instance/remotes'),
      ])
      setKeys(keyRes.keys)
      setRemotes(remoteRes.remotes)
      await refreshInstances()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '加载实例配置失败')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  const createKey = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!keyName.trim()) return
    setCreatingKey(true)
    try {
      const body: { name: string; expires_at?: string } = { name: keyName.trim() }
      if (keyExpiry) body.expires_at = new Date(keyExpiry).toISOString()
      const res = await apiFetch<{ key: InstanceApiKeyDTO; secret: string }>('/api/instance/keys', {
        method: 'POST',
        body: JSON.stringify(body),
      })
      setRevealedSecret(res.secret)
      setKeySheetOpen(false)
      setKeyName('')
      setKeyExpiry('')
      toast.success('实例 API 密钥已创建，请立即复制保存')
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '创建密钥失败')
    } finally {
      setCreatingKey(false)
    }
  }

  const revokeKey = async () => {
    if (!revokeTarget) return
    setRevoking(true)
    try {
      await apiFetch(`/api/instance/keys/${revokeTarget.id}/revoke`, { method: 'POST' })
      toast.success(`已吊销密钥「${revokeTarget.name}」`)
      setRevokeTarget(null)
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '吊销失败')
    } finally {
      setRevoking(false)
    }
  }

  const openCreateRemote = () => {
    setEditingRemote(null)
    setRemoteForm({ name: '', base_url: '', api_key: '' })
    setRemoteSheetOpen(true)
  }

  const openEditRemote = (remote: RemoteInstanceDTO) => {
    setEditingRemote(remote)
    setRemoteForm({ name: remote.name, base_url: remote.base_url, api_key: '' })
    setRemoteSheetOpen(true)
  }

  const saveRemote = async (e: React.FormEvent) => {
    e.preventDefault()
    setSavingRemote(true)
    try {
      if (editingRemote) {
        const payload: { name: string; base_url: string; api_key?: string } = {
          name: remoteForm.name.trim(),
          base_url: remoteForm.base_url.trim(),
        }
        if (remoteForm.api_key.trim()) payload.api_key = remoteForm.api_key.trim()
        const res = await apiFetch<{ remote: RemoteInstanceDTO }>(`/api/instance/remotes/${editingRemote.id}`, {
          method: 'PATCH',
          body: JSON.stringify(payload),
        })
        if (res.remote.status !== 'online') {
          toast.error(res.remote.last_error || '远程实例已保存，但当前无法连通')
        } else {
          toast.success('远程实例已更新')
        }
      } else {
        const res = await apiFetch<{ remote: RemoteInstanceDTO }>('/api/instance/remotes', {
          method: 'POST',
          body: JSON.stringify({
            name: remoteForm.name.trim(),
            base_url: remoteForm.base_url.trim(),
            api_key: remoteForm.api_key.trim(),
          }),
        })
        if (res.remote.status !== 'online') {
          toast.error(res.remote.last_error || '远程实例已保存，但当前无法连通')
        } else {
          toast.success('远程实例已连接')
        }
      }
      setRemoteSheetOpen(false)
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '保存远程实例失败')
    } finally {
      setSavingRemote(false)
    }
  }

  const checkRemote = async (remote: RemoteInstanceDTO) => {
    setCheckingId(remote.id)
    try {
      await apiFetch(`/api/instance/remotes/${remote.id}/check`, { method: 'POST' })
      toast.success(`「${remote.name}」连接正常`)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '探测失败')
    } finally {
      setCheckingId(null)
      await load()
    }
  }

  const deleteRemote = async () => {
    if (!deleteTarget) return
    setDeleting(true)
    try {
      await apiFetch(`/api/instance/remotes/${deleteTarget.id}`, { method: 'DELETE' })
      toast.success(`已移除远程实例「${deleteTarget.name}」`)
      setDeleteTarget(null)
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '删除失败')
    } finally {
      setDeleting(false)
    }
  }

  if (loading) {
    return (
      <div className="flex justify-center py-10">
        <Spinner />
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-4">
      <Card>
        <CardHeader className="flex flex-row items-start justify-between gap-4">
          <div className="flex flex-col gap-1">
            <CardTitle className="text-base">本机实例 API 密钥</CardTitle>
            <CardDescription>
              供其他 Kanadroute 实例连接本机并管理账号组。密钥只在创建时显示一次，数据库仅保存哈希。人类登录仍使用当前会话，后续可叠加 SSO / Passkey。
            </CardDescription>
          </div>
          <Button size="sm" onClick={() => setKeySheetOpen(true)}>
            <PlusIcon data-icon="inline-start" />
            创建密钥
          </Button>
        </CardHeader>
        <CardContent>
          {keys.length === 0 ? (
            <Empty className="border">
              <EmptyHeader>
                <EmptyTitle>还没有实例密钥</EmptyTitle>
                <EmptyDescription>创建后把密钥交给需要连接本机的另一台 Kanadroute。</EmptyDescription>
              </EmptyHeader>
            </Empty>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>名称</TableHead>
                  <TableHead>前缀</TableHead>
                  <TableHead>状态</TableHead>
                  <TableHead>最近使用</TableHead>
                  <TableHead>过期时间</TableHead>
                  <TableHead>创建时间</TableHead>
                  <TableHead className="text-right">操作</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {keys.map((key) => (
                  <TableRow key={key.id}>
                    <TableCell>{key.name}</TableCell>
                    <TableCell className="font-mono text-xs">{key.key_prefix}</TableCell>
                    <TableCell>
                      <Badge variant={key.status === 'active' ? 'secondary' : 'outline'}>{keyStatusLabel(key.status)}</Badge>
                    </TableCell>
                    <TableCell className="tabular-nums text-muted-foreground">{formatDateTime(key.last_used_at)}</TableCell>
                    <TableCell className="tabular-nums text-muted-foreground">{formatDateTime(key.expires_at)}</TableCell>
                    <TableCell className="tabular-nums text-muted-foreground">{formatDateTime(key.created_at)}</TableCell>
                    <TableCell className="text-right">
                      {key.status === 'active' && (
                        <Button variant="outline" size="sm" onClick={() => setRevokeTarget(key)}>
                          吊销
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="flex flex-row items-start justify-between gap-4">
          <div className="flex flex-col gap-1">
            <CardTitle className="text-base">远程实例</CardTitle>
            <CardDescription>
              使用对方签发的 `kr-inst-` 密钥连接。保存后密钥加密存储，不会回传到浏览器。切换实例后由本机代理管理对方账号组。
            </CardDescription>
          </div>
          <Button size="sm" onClick={openCreateRemote}>
            <PlusIcon data-icon="inline-start" />
            添加实例
          </Button>
        </CardHeader>
        <CardContent>
          {remotes.length === 0 ? (
            <Empty className="border">
              <EmptyHeader>
                <EmptyTitle>还没有远程实例</EmptyTitle>
                <EmptyDescription>先在对方系统设置中创建实例密钥，再把地址和密钥填到这里。</EmptyDescription>
              </EmptyHeader>
            </Empty>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>名称</TableHead>
                  <TableHead>地址</TableHead>
                  <TableHead>状态</TableHead>
                  <TableHead>最近检测</TableHead>
                  <TableHead className="text-right">操作</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {remotes.map((remote) => (
                  <TableRow key={remote.id}>
                    <TableCell>
                      <div className="flex flex-col gap-0.5">
                        <span>{remote.name}</span>
                        {remote.last_error && (
                          <span className="text-xs text-muted-foreground">{remote.last_error}</span>
                        )}
                      </div>
                    </TableCell>
                    <TableCell className="font-mono text-xs">{remote.base_url}</TableCell>
                    <TableCell>
                      <Badge variant={remoteStatusVariant(remote.status)}>{remoteStatusLabel(remote.status)}</Badge>
                    </TableCell>
                    <TableCell className="tabular-nums text-muted-foreground">{formatDateTime(remote.last_checked_at)}</TableCell>
                    <TableCell>
                      <div className="flex justify-end gap-2">
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={checkingId === remote.id}
                          onClick={() => void checkRemote(remote)}
                        >
                          {checkingId === remote.id ? <Spinner data-icon="inline-start" /> : <RefreshCwIcon data-icon="inline-start" />}
                          {checkingId === remote.id ? '检测中' : '检测'}
                        </Button>
                        <Button variant="outline" size="sm" onClick={() => openEditRemote(remote)}>
                          编辑
                        </Button>
                        <Button variant="outline" size="sm" onClick={() => setDeleteTarget(remote)}>
                          <Trash2Icon data-icon="inline-start" />
                          移除
                        </Button>
                      </div>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <Sheet open={keySheetOpen} onOpenChange={setKeySheetOpen}>
        <SheetContent className="flex flex-col">
          <SheetHeader>
            <SheetTitle>创建实例 API 密钥</SheetTitle>
            <SheetDescription>密钥明文只显示一次。请复制后交给需要连接本机的实例。</SheetDescription>
          </SheetHeader>
          <form onSubmit={createKey} className="flex min-h-0 flex-1 flex-col">
            <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
              <FieldGroup>
                <Field>
                  <FieldLabel htmlFor="instance-key-name">名称</FieldLabel>
                  <Input
                    id="instance-key-name"
                    value={keyName}
                    onChange={(e) => setKeyName(e.target.value)}
                    required
                    placeholder="例如：华东节点接入"
                  />
                </Field>
                <Field>
                  <FieldLabel htmlFor="instance-key-expiry">过期时间（可选）</FieldLabel>
                  <Input
                    id="instance-key-expiry"
                    type="datetime-local"
                    value={keyExpiry}
                    onChange={(e) => setKeyExpiry(e.target.value)}
                  />
                  <FieldDescription>留空表示长期有效，直到手动吊销。</FieldDescription>
                </Field>
              </FieldGroup>
            </div>
            <SheetFooter className="flex-row justify-end gap-2 border-t pt-3">
              <Button type="button" variant="outline" onClick={() => setKeySheetOpen(false)}>
                取消
              </Button>
              <Button type="submit" disabled={creatingKey}>
                {creatingKey && <Spinner data-icon="inline-start" />}
                {creatingKey ? '创建中' : '创建密钥'}
              </Button>
            </SheetFooter>
          </form>
        </SheetContent>
      </Sheet>

      <Sheet open={Boolean(revealedSecret)} onOpenChange={(open) => !open && setRevealedSecret(null)}>
        <SheetContent className="flex flex-col">
          <SheetHeader>
            <SheetTitle>请立即保存实例密钥</SheetTitle>
            <SheetDescription>关闭后无法再次查看明文。不要把密钥发给浏览器以外的不可信环境。</SheetDescription>
          </SheetHeader>
          <div className="flex min-h-0 flex-1 flex-col gap-3 px-4 py-4">
            <div className="rounded-lg border bg-muted/40 p-3 font-mono text-sm break-all">{revealedSecret}</div>
            <Button
              variant="outline"
              onClick={async () => {
                if (!revealedSecret) return
                const ok = await copyText(revealedSecret)
                if (ok) toast.success('已复制到剪贴板')
                else toast.error('自动复制失败，请手动选中上方密钥复制')
              }}
            >
              <KeyRoundIcon data-icon="inline-start" />
              复制密钥
            </Button>
          </div>
          <SheetFooter className="border-t pt-3">
            <Button onClick={() => setRevealedSecret(null)}>我已保存</Button>
          </SheetFooter>
        </SheetContent>
      </Sheet>

      <Sheet open={remoteSheetOpen} onOpenChange={setRemoteSheetOpen}>
        <SheetContent className="flex flex-col">
          <SheetHeader>
            <SheetTitle>{editingRemote ? '编辑远程实例' : '添加远程实例'}</SheetTitle>
            <SheetDescription>填写对方控制台地址和对方签发的实例 API 密钥。连接由本机后端发起。</SheetDescription>
          </SheetHeader>
          <form onSubmit={saveRemote} className="flex min-h-0 flex-1 flex-col">
            <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
              <FieldGroup>
                <Field>
                  <FieldLabel htmlFor="remote-name">显示名称</FieldLabel>
                  <Input
                    id="remote-name"
                    value={remoteForm.name}
                    onChange={(e) => setRemoteForm((p) => ({ ...p, name: e.target.value }))}
                    required
                  />
                </Field>
                <Field>
                  <FieldLabel htmlFor="remote-url">远程地址</FieldLabel>
                  <Input
                    id="remote-url"
                    value={remoteForm.base_url}
                    onChange={(e) => setRemoteForm((p) => ({ ...p, base_url: e.target.value }))}
                    required
                    placeholder="https://peer.example:8000"
                    spellCheck={false}
                    autoCapitalize="none"
                  />
                  <FieldDescription>仅支持 http 或 https，不要附带账号密码。</FieldDescription>
                </Field>
                <Field>
                  <FieldLabel htmlFor="remote-key">{editingRemote ? '新的 API 密钥（可选）' : 'API 密钥'}</FieldLabel>
                  <Input
                    id="remote-key"
                    type="password"
                    value={remoteForm.api_key}
                    onChange={(e) => setRemoteForm((p) => ({ ...p, api_key: e.target.value }))}
                    required={!editingRemote}
                    placeholder="kr-inst-..."
                    autoComplete="off"
                    spellCheck={false}
                  />
                  <FieldDescription>
                    {editingRemote ? '留空则继续使用已加密保存的密钥。' : '使用对方「实例 API 密钥」中创建的 kr-inst- 密钥。'}
                  </FieldDescription>
                </Field>
              </FieldGroup>
            </div>
            <SheetFooter className="flex-row justify-end gap-2 border-t pt-3">
              <Button type="button" variant="outline" onClick={() => setRemoteSheetOpen(false)}>
                取消
              </Button>
              <Button type="submit" disabled={savingRemote}>
                {savingRemote && <Spinner data-icon="inline-start" />}
                {savingRemote ? '保存中' : '保存'}
              </Button>
            </SheetFooter>
          </form>
        </SheetContent>
      </Sheet>

      <AlertDialog open={Boolean(revokeTarget)} onOpenChange={(open) => !open && setRevokeTarget(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>吊销实例密钥</AlertDialogTitle>
            <AlertDialogDescription>
              吊销后，使用「{revokeTarget?.name}」连接本机的其他实例将立即失效。
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>取消</AlertDialogCancel>
            <AlertDialogAction disabled={revoking} onClick={() => void revokeKey()}>
              {revoking ? '吊销中' : '确认吊销'}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={Boolean(deleteTarget)} onOpenChange={(open) => !open && setDeleteTarget(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>移除远程实例</AlertDialogTitle>
            <AlertDialogDescription>
              将删除「{deleteTarget?.name}」的连接记录和已保存密钥，不会改动对方实例上的数据。
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>取消</AlertDialogCancel>
            <AlertDialogAction disabled={deleting} onClick={() => void deleteRemote()}>
              {deleting ? '移除中' : '确认移除'}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
