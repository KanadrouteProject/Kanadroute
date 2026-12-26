import { useEffect, useRef, useState } from 'react'
import { CheckCircle2Icon, CheckIcon, CopyIcon, ExternalLinkIcon } from 'lucide-react'
import { toast } from 'sonner'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet'
import { Combobox } from '@/components/ui/combobox'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Button } from '@/components/ui/button'
import { Field, FieldDescription, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Spinner } from '@/components/ui/spinner'
import { apiFetch } from '@/lib/api'
import { copyText } from '@/lib/clipboard'
import type { AuthFlowSpec, PluginDTO } from '@/types'

interface SessionPayload {
  session_id: string
  status: string
  auth_url?: string | null
  callback_url?: string | null
  message?: string
}

export function PluginAuthWizard({
  open,
  onOpenChange,
  plugins,
  defaultPluginId,
  reauthAccountId,
  onSuccess,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  plugins: PluginDTO[]
  defaultPluginId?: string
  reauthAccountId?: string | null
  onSuccess: () => void
}) {
  const usable = plugins.filter((p) => (p.ui_schema?.auth_flows?.length || 0) > 0)
  const [pluginId, setPluginId] = useState(defaultPluginId || usable[0]?.id || '')
  const selectedPlugin = usable.find((p) => p.id === pluginId) || usable[0]
  const flows = selectedPlugin?.ui_schema?.auth_flows || []
  const [flowId, setFlowId] = useState(flows[0]?.id || '')
  const activeFlow: AuthFlowSpec | undefined = flows.find((f) => f.id === flowId) || flows[0]
  const [region, setRegion] = useState(activeFlow?.regions?.[0] || 'default')
  const [formValues, setFormValues] = useState<Record<string, string>>({})
  const [session, setSession] = useState<SessionPayload | null>(null)
  const [callbackUrl, setCallbackUrl] = useState('')
  const [busy, setBusy] = useState(false)
  const [pollMsg, setPollMsg] = useState('')
  const [copiedUrl, setCopiedUrl] = useState(false)
  const pollTimer = useRef<number | null>(null)
  const copiedTimer = useRef<number | null>(null)

  useEffect(() => {
    if (open) {
      const pid = defaultPluginId || usable[0]?.id || ''
      setPluginId(pid)
      const p = usable.find((x) => x.id === pid)
      const f = p?.ui_schema?.auth_flows?.[0]
      setFlowId(f?.id || '')
      setRegion(f?.regions?.[0] || 'default')
      setFormValues({})
      setSession(null)
      setCallbackUrl('')
      setPollMsg('')
      setCopiedUrl(false)
    }
    return () => {
      if (pollTimer.current) window.clearInterval(pollTimer.current)
      if (copiedTimer.current) window.clearTimeout(copiedTimer.current)
    }
  }, [open, defaultPluginId])

  useEffect(() => {
    if (activeFlow) {
      setRegion(activeFlow.regions?.[0] || 'default')
      setSession(null)
      setPollMsg('')
      setCopiedUrl(false)
      if (pollTimer.current) window.clearInterval(pollTimer.current)
    }
  }, [flowId, pluginId])

  const startFlow = async () => {
    if (!selectedPlugin || !activeFlow) return
    setBusy(true)
    setPollMsg('')
    try {
      const res = await apiFetch<SessionPayload>(
        `/api/accounts/auth/${selectedPlugin.id}/${activeFlow.id}/start`,
        {
          method: 'POST',
          body: JSON.stringify({
            ...formValues,
            region,
            reauth_account_id: reauthAccountId || undefined,
          }),
        },
      )
      setSession(res)
      setPollMsg(res.message || '')

      if (activeFlow.kind === 'form') {
        const pollRes = await apiFetch<{ status: string; message?: string }>(
          `/api/accounts/auth/${selectedPlugin.id}/${activeFlow.id}/poll/${res.session_id}`,
        )
        if (pollRes.status === 'completed') {
          toast.success(pollRes.message || '账号添加成功')
          onSuccess()
          onOpenChange(false)
        } else {
          toast.error(pollRes.message || '添加失败')
        }
        return
      }

      if (activeFlow.kind === 'device_poll') {
        if (pollTimer.current) window.clearInterval(pollTimer.current)
        pollTimer.current = window.setInterval(async () => {
          try {
            const pr = await apiFetch<{ status: string; message?: string }>(
              `/api/accounts/auth/${selectedPlugin.id}/${activeFlow.id}/poll/${res.session_id}`,
            )
            setPollMsg(pr.message || '')
            if (pr.status === 'completed') {
              if (pollTimer.current) window.clearInterval(pollTimer.current)
              toast.success('授权成功，账号已保存')
              onSuccess()
              onOpenChange(false)
            } else if (pr.status === 'error' || pr.status === 'expired' || pr.status === 'cancelled') {
              if (pollTimer.current) window.clearInterval(pollTimer.current)
              toast.error(pr.message || '授权失败')
            }
          } catch {
            // retry silently
          }
        }, 2000)
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '启动授权流程失败')
    } finally {
      setBusy(false)
    }
  }

  const submitCallback = async () => {
    if (!selectedPlugin || !activeFlow || !session || !callbackUrl.trim()) return
    setBusy(true)
    try {
      const res = await apiFetch<{ status: string; message?: string }>(
        `/api/accounts/auth/${selectedPlugin.id}/${activeFlow.id}/callback/${session.session_id}`,
        {
          method: 'POST',
          body: JSON.stringify({ callback_url: callbackUrl.trim() }),
        },
      )
      if (res.status === 'completed') {
        toast.success(res.message || '授权成功')
        onSuccess()
        onOpenChange(false)
      } else {
        toast.error(res.message || '回调校验失败')
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '提交回调失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="flex flex-col">
        <SheetHeader>
          <SheetTitle>{reauthAccountId ? '重新授权账号' : '添加上游账号'}</SheetTitle>
          <SheetDescription>根据插件声明的认证方式完成授权或凭证录入。</SheetDescription>
        </SheetHeader>

        <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 py-4">
          {!reauthAccountId && (
            <Field>
              <FieldLabel>目标插件</FieldLabel>
              <Combobox
                value={pluginId}
                onValueChange={setPluginId}
                placeholder="选择插件"
                searchPlaceholder="搜索插件..."
                options={usable.map((p) => ({
                  value: p.id,
                  label: `${p.name} (${p.id})`,
                }))}
              />
            </Field>
          )}

          {flows.length > 0 && (
            <Tabs value={activeFlow?.id} onValueChange={setFlowId} className="flex flex-col gap-4">
              <TabsList className="w-full justify-start overflow-x-auto">
                {flows.map((f) => (
                  <TabsTrigger key={f.id} value={f.id}>
                    {f.label}
                  </TabsTrigger>
                ))}
              </TabsList>

              {flows.map((flow) => (
                <TabsContent key={flow.id} value={flow.id} className="flex flex-col gap-4">
                  {flow.description && (
                    <Alert>
                      <AlertTitle>{flow.label}</AlertTitle>
                      <AlertDescription>{flow.description}</AlertDescription>
                    </Alert>
                  )}

                  {flow.regions.length > 1 && (
                    <Field>
                      <FieldLabel>区域</FieldLabel>
                      <Combobox
                        value={region}
                        onValueChange={(nextRegion) => {
                          setRegion(nextRegion)
                          setSession(null)
                          setPollMsg('')
                          setCopiedUrl(false)
                          if (pollTimer.current) window.clearInterval(pollTimer.current)
                        }}
                        searchable={false}
                        options={flow.regions.map((r) => ({
                          value: r,
                          label: r.toUpperCase(),
                        }))}
                      />
                    </Field>
                  )}

                  {flow.kind === 'form' && (
                    <FieldGroup>
                      {flow.fields.map((field) => (
                        <Field key={field.name}>
                          <FieldLabel>{field.label}</FieldLabel>
                          <Input
                            type={field.input_type === 'password' ? 'password' : 'text'}
                            placeholder={field.placeholder}
                            value={formValues[field.name] || ''}
                            onChange={(e) =>
                              setFormValues((prev) => ({ ...prev, [field.name]: e.target.value }))
                            }
                          />
                          {field.description && <FieldDescription>{field.description}</FieldDescription>}
                        </Field>
                      ))}
                    </FieldGroup>
                  )}

                  {session?.auth_url && (
                    <div className="flex flex-col gap-3 rounded-lg border p-3">
                      <Field>
                        <FieldLabel htmlFor="auth-flow-url">授权链接</FieldLabel>
                        <Textarea
                          id="auth-flow-url"
                          readOnly
                          rows={3}
                          value={session.auth_url}
                          className="min-h-0 resize-none font-mono text-xs break-all select-all"
                          onFocus={(e) => e.currentTarget.select()}
                          onClick={(e) => e.currentTarget.select()}
                        />
                        <FieldDescription>
                          点击链接框可全选手动复制，或点击下方按钮直接打开/复制授权链接。
                        </FieldDescription>
                      </Field>
                      <div className="flex flex-wrap items-center gap-2">
                        <Button
                          type="button"
                          size="sm"
                          onClick={() => window.open(session.auth_url!, '_blank', 'noopener,noreferrer')}
                        >
                          <ExternalLinkIcon data-icon="inline-start" />
                          打开授权页面
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          onClick={async () => {
                            const ok = await copyText(session.auth_url!)
                            if (ok) {
                              setCopiedUrl(true)
                              if (copiedTimer.current) window.clearTimeout(copiedTimer.current)
                              copiedTimer.current = window.setTimeout(() => setCopiedUrl(false), 2000)
                              toast.success('授权链接已复制')
                            } else {
                              toast.error('自动复制失败，请从上方授权链接框手动复制')
                            }
                          }}
                        >
                          {copiedUrl ? (
                            <CheckIcon data-icon="inline-start" />
                          ) : (
                            <CopyIcon data-icon="inline-start" />
                          )}
                          {copiedUrl ? '已复制' : '复制链接'}
                        </Button>
                      </div>
                      {pollMsg && (
                        <div className="flex items-center gap-2 text-xs text-muted-foreground">
                          {flow.kind === 'device_poll' ? <Spinner /> : <CheckCircle2Icon className="size-3.5" />}
                          <span>{pollMsg}</span>
                        </div>
                      )}
                      {flow.supports_manual_callback && (
                        <Field>
                          <FieldLabel>粘贴完整回调 URL</FieldLabel>
                          <Textarea
                            placeholder="http://127.0.0.1:.../oauth/callback?code=..."
                            value={callbackUrl}
                            onChange={(e) => setCallbackUrl(e.target.value)}
                          />
                          <Button type="button" size="sm" disabled={busy || !callbackUrl.trim()} onClick={submitCallback}>
                            提交回调完成授权
                          </Button>
                        </Field>
                      )}
                    </div>
                  )}
                </TabsContent>
              ))}
            </Tabs>
          )}
        </div>

        <SheetFooter className="flex-row justify-end gap-2 border-t pt-3">
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            关闭
          </Button>
          {(!session || activeFlow?.kind === 'form') && (
            <Button type="button" disabled={busy || !activeFlow} onClick={startFlow}>
              {busy && <Spinner data-icon="inline-start" />}
              {activeFlow?.kind === 'form' ? '提交保存' : '开始授权流程'}
            </Button>
          )}
        </SheetFooter>
      </SheetContent>
    </Sheet>
  )
}
