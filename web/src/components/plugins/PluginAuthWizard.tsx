import { useEffect, useMemo, useRef, useState } from 'react'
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
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Textarea } from '@/components/ui/textarea'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Spinner } from '@/components/ui/spinner'
import {
  CredentialImportPanel,
  getImportFormatsForPlugin,
} from '@/components/plugins/CredentialImportSheet'
import { SchemaFormRenderer } from '@/components/plugins/SchemaFormRenderer'
import { apiFetch } from '@/lib/api'
import { copyText } from '@/lib/clipboard'
import type { AccountDTO, AuthFlowSpec, PluginDTO } from '@/types'

const IMPORT_TAB_ID = '__import__'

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
  reauthAccount,
  onSuccess,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  plugins: PluginDTO[]
  defaultPluginId?: string
  reauthAccountId?: string | null
  reauthAccount?: AccountDTO | null
  onSuccess: () => void
}) {
  const effectiveReauthId = reauthAccount?.id || reauthAccountId || null
  const isReauth = Boolean(effectiveReauthId)

  const usable = useMemo(
    () =>
      plugins.filter((p) => {
        const hasAuth = (p.ui_schema?.auth_flows?.length || 0) > 0
        const hasImport = getImportFormatsForPlugin(p, { reauthOnly: isReauth }).length > 0
        return hasAuth || hasImport
      }),
    [plugins, isReauth],
  )

  const [pluginId, setPluginId] = useState(defaultPluginId || usable[0]?.id || '')
  const selectedPlugin =
    usable.find((p) => p.id === (reauthAccount?.plugin_id || pluginId)) || usable[0]

  const flows = useMemo(() => {
    const all = selectedPlugin?.ui_schema?.auth_flows || []
    if (!isReauth) return all
    const reauthFlows = all.filter((f) => f.supports_reauth)
    return reauthFlows.length > 0 ? reauthFlows : all
  }, [selectedPlugin, isReauth])

  const importFormats = useMemo(
    () => getImportFormatsForPlugin(selectedPlugin, { reauthOnly: isReauth }),
    [selectedPlugin, isReauth],
  )
  const hasImportTab = importFormats.length > 0

  const [flowId, setFlowId] = useState(flows[0]?.id || (hasImportTab ? IMPORT_TAB_ID : ''))
  const isImportActive = flowId === IMPORT_TAB_ID && hasImportTab
  const activeFlow: AuthFlowSpec | undefined = isImportActive
    ? undefined
    : flows.find((f) => f.id === flowId) || flows[0]

  const [region, setRegion] = useState(activeFlow?.regions?.[0] || 'default')
  const [formValues, setFormValues] = useState<Record<string, unknown>>({})
  const [session, setSession] = useState<SessionPayload | null>(null)
  const [callbackUrl, setCallbackUrl] = useState('')
  const [busy, setBusy] = useState(false)
  const [pollMsg, setPollMsg] = useState('')
  const [copiedUrl, setCopiedUrl] = useState(false)
  const pollTimer = useRef<number | null>(null)
  const copiedTimer = useRef<number | null>(null)

  const targetReauthAccount = useMemo<AccountDTO | null>(() => {
    if (reauthAccount) return reauthAccount
    if (!effectiveReauthId || !selectedPlugin) return null
    return {
      id: effectiveReauthId,
      plugin_id: selectedPlugin.id,
      external_uid: null,
      region: 'default',
      alias: '',
      kind: 'oauth',
      device_id: null,
      email: null,
      status: 'active',
      enabled: true,
      manual_disabled: false,
      manual_until: null,
      manual_reason: null,
      reauth_required: true,
      auth_error_code: null,
      cred_generation: 1,
      concurrency_limit: 0,
      active_requests: 0,
      checkin_enabled: true,
      cooldown_remaining: 0,
      credits_remaining: null,
      last_checkin: null,
      last_checkin_at: null,
      last_error: null,
      state: {},
    }
  }, [reauthAccount, effectiveReauthId, selectedPlugin])

  useEffect(() => {
    if (open) {
      const pid = reauthAccount?.plugin_id || defaultPluginId || usable[0]?.id || ''
      setPluginId(pid)
      const p = usable.find((x) => x.id === pid) || usable[0]
      const allFlows = p?.ui_schema?.auth_flows || []
      const availFlows = isReauth
        ? allFlows.filter((f) => f.supports_reauth).length > 0
          ? allFlows.filter((f) => f.supports_reauth)
          : allFlows
        : allFlows
      const firstFlow = availFlows[0]
      const canImport = getImportFormatsForPlugin(p, { reauthOnly: isReauth }).length > 0
      setFlowId(firstFlow?.id || (canImport ? IMPORT_TAB_ID : ''))
      setRegion(firstFlow?.regions?.[0] || 'default')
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
  }, [open, defaultPluginId, reauthAccount?.id, isReauth])

  useEffect(() => {
    if (activeFlow) {
      setRegion(activeFlow.regions?.[0] || 'default')
      const defaults: Record<string, unknown> = {}
      for (const f of activeFlow.fields || []) {
        if (f.default !== undefined) defaults[f.name] = f.default
      }
      setFormValues(defaults)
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
            reauth_account_id: effectiveReauthId || undefined,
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

  const showTabBar = flows.length + (hasImportTab ? 1 : 0) > 1

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="flex flex-col">
        <SheetHeader>
          <SheetTitle>{isReauth ? '重新授权账号' : '添加上游账号'}</SheetTitle>
          <SheetDescription>根据插件声明的认证方式完成授权、凭证录入或文件导入。</SheetDescription>
        </SheetHeader>

        {!isReauth && (
          <div className="px-4 pt-4">
            <Field>
              <FieldLabel>目标插件</FieldLabel>
              <Combobox
                value={selectedPlugin?.id || ''}
                onValueChange={(nextPid) => {
                  setPluginId(nextPid)
                  const p = usable.find((x) => x.id === nextPid)
                  const first = p?.ui_schema?.auth_flows?.[0]
                  const canImport = getImportFormatsForPlugin(p, { reauthOnly: isReauth }).length > 0
                  setFlowId(first?.id || (canImport ? IMPORT_TAB_ID : ''))
                }}
                placeholder="选择插件"
                searchPlaceholder="搜索插件..."
                options={usable.map((p) => ({
                  value: p.id,
                  label: `${p.name} (${p.id})`,
                }))}
              />
            </Field>
          </div>
        )}

        {(flows.length > 0 || hasImportTab) && (
          <Tabs
            value={isImportActive ? IMPORT_TAB_ID : activeFlow?.id}
            onValueChange={setFlowId}
            className="flex min-h-0 flex-1 flex-col"
          >
            {showTabBar && (
              <div className="px-4 pt-4">
                <TabsList className="w-full justify-start overflow-x-auto">
                  {flows.map((f) => (
                    <TabsTrigger key={f.id} value={f.id}>
                      {f.label}
                    </TabsTrigger>
                  ))}
                  {hasImportTab && (
                    <TabsTrigger value={IMPORT_TAB_ID}>导入凭据</TabsTrigger>
                  )}
                </TabsList>
              </div>
            )}

            {hasImportTab && isImportActive && (
              <TabsContent value={IMPORT_TAB_ID} className="mt-0 flex min-h-0 flex-1 flex-col">
                <CredentialImportPanel
                  plugins={selectedPlugin ? [selectedPlugin] : []}
                  lockedPluginId={selectedPlugin?.id}
                  reauthAccount={targetReauthAccount}
                  active={open && isImportActive}
                  inSheet
                  onSuccess={() => onSuccess()}
                  onClose={() => onOpenChange(false)}
                />
              </TabsContent>
            )}

            {!isImportActive && (
              <>
                <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 py-4">
                  {flows.map((flow) => (
                    <TabsContent key={flow.id} value={flow.id} className="mt-0 flex flex-col gap-4">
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
                        <SchemaFormRenderer
                          sections={[
                            {
                              id: `flow-${flow.id}`,
                              title: flow.label,
                              fields: flow.fields,
                            },
                          ]}
                          values={formValues}
                          onChange={(name, val) =>
                            setFormValues((prev) => ({ ...prev, [name]: val }))
                          }
                        />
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
              </>
            )}
          </Tabs>
        )}
      </SheetContent>
    </Sheet>
  )
}
