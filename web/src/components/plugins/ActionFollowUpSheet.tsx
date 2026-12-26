import { useEffect, useMemo, useState } from 'react'
import { CopyIcon, SearchIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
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
import { Textarea } from '@/components/ui/textarea'
import { SchemaFormRenderer } from '@/components/plugins/SchemaFormRenderer'
import { apiFetch } from '@/lib/api'
import { copyText } from '@/lib/clipboard'
import type {
  AccountActionSpec,
  AccountDTO,
  ActionFollowUp,
  ActionResultDTO,
} from '@/types'

interface ActionFollowUpSheetProps {
  open: boolean
  accountId: string | null
  accountLabel?: string
  followUp: ActionFollowUp | null
  onOpenChange: (open: boolean) => void
  onSubmitted: (res: ActionResultDTO) => void
}

export function ActionFollowUpSheet({
  open,
  accountId,
  accountLabel,
  followUp,
  onOpenChange,
  onSubmitted,
}: ActionFollowUpSheetProps) {
  const [selected, setSelected] = useState<string[]>([])
  const [search, setSearch] = useState('')
  const [formValues, setFormValues] = useState<Record<string, unknown>>({})
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (!open || !followUp) {
      setSelected([])
      setSearch('')
      setFormValues({})
      return
    }
    const defaults: Record<string, unknown> = {}
    for (const f of followUp.fields ?? []) {
      if (f.default !== undefined) defaults[f.name] = f.default
    }
    setFormValues(defaults)
    setSelected([])
    setSearch('')
  }, [open, followUp])

  const options = followUp?.options ?? []
  const filteredOptions = useMemo(() => {
    const q = search.trim().toLowerCase()
    if (!q) return options
    return options.filter(
      (opt) =>
        opt.label.toLowerCase().includes(q) ||
        opt.value.toLowerCase().includes(q) ||
        (opt.description ?? '').toLowerCase().includes(q),
    )
  }, [options, search])

  const selectable = useMemo(() => options.filter((o) => !o.disabled), [options])

  const toggle = (value: string, checked: boolean) => {
    setSelected((prev) => (checked ? (prev.includes(value) ? prev : [...prev, value]) : prev.filter((x) => x !== value)))
  }

  const submitPayload = async (payload: Record<string, unknown>) => {
    if (!accountId || !followUp?.submit_action_id) return
    setSubmitting(true)
    try {
      const res = await apiFetch<ActionResultDTO>(
        `/api/accounts/${accountId}/actions/${followUp.submit_action_id}`,
        { method: 'POST', body: JSON.stringify(payload) },
      )
      if (!res.ok) {
        toast.error(res.message || '操作失败')
        return
      }
      if (res.message) toast.success(res.message)
      onSubmitted(res)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '提交失败')
    } finally {
      setSubmitting(false)
    }
  }

  const handleCopy = async () => {
    const text = followUp?.copy_text ?? ''
    if (!text) return
    const ok = await copyText(text)
    if (ok) toast.success('已复制到剪贴板')
    else toast.error('复制失败，请手动选中复制')
  }

  return (
    <Sheet open={open && followUp !== null} onOpenChange={onOpenChange}>
      <SheetContent size="lg" className="flex flex-col">
        <SheetHeader>
          <SheetTitle>{followUp?.title || '后续操作'}</SheetTitle>
          <SheetDescription>
            {accountLabel ? `账号 ${accountLabel} · ` : ''}
            {followUp?.description || '请完成以下操作。'}
          </SheetDescription>
        </SheetHeader>

        {followUp?.kind === 'multi_select' && (
          <>
            <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-4 py-4">
              {options.length > 8 && (
                <InputGroup>
                  <InputGroupAddon align="inline-start">
                    <SearchIcon />
                  </InputGroupAddon>
                  <InputGroupInput
                    placeholder="搜索可选项..."
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                  />
                </InputGroup>
              )}
              {filteredOptions.length === 0 ? (
                <Empty>
                  <EmptyHeader>
                    <EmptyTitle>{followUp.empty_title || '没有可选项'}</EmptyTitle>
                    {followUp.empty_description && (
                      <EmptyDescription>{followUp.empty_description}</EmptyDescription>
                    )}
                  </EmptyHeader>
                </Empty>
              ) : (
                <div className="flex flex-col gap-2">
                  {filteredOptions.map((opt) => {
                    const disabled = Boolean(opt.disabled)
                    return (
                      <label
                        key={opt.value}
                        className="flex items-start gap-2.5 rounded-md border px-3 py-2.5"
                      >
                        <Checkbox
                          checked={disabled || selected.includes(opt.value)}
                          disabled={disabled}
                          onCheckedChange={(chk) => toggle(opt.value, Boolean(chk))}
                          className="mt-0.5 shrink-0"
                        />
                        <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                          <span className="flex min-w-0 items-center gap-2">
                            <span className="truncate font-mono text-sm">{opt.label}</span>
                            {opt.badge && (
                              <Badge variant="secondary" className="shrink-0">
                                {opt.badge}
                              </Badge>
                            )}
                          </span>
                          {opt.description && (
                            <span className="text-xs text-muted-foreground">{opt.description}</span>
                          )}
                        </span>
                      </label>
                    )
                  })}
                </div>
              )}
            </div>
            <SheetFooter className="flex-row flex-wrap items-center justify-end gap-2 border-t pt-3">
              <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
                取消
              </Button>
              {followUp.submit_action_id && selectable.length > 0 && (
                <Button
                  type="button"
                  variant="secondary"
                  disabled={submitting}
                  onClick={() =>
                    void submitPayload({
                      [followUp.submit_field || 'selected']: selectable.map((o) => o.value),
                    })
                  }
                >
                  {followUp.select_all_label || '全选可选项'} ({selectable.length})
                </Button>
              )}
              {followUp.submit_action_id && (
                <Button
                  type="button"
                  disabled={submitting || selected.length === 0}
                  onClick={() =>
                    void submitPayload({
                      [followUp.submit_field || 'selected']: selected,
                    })
                  }
                >
                  {submitting && <Spinner data-icon="inline-start" />}
                  {followUp.submit_label || '确认'} ({selected.length})
                </Button>
              )}
            </SheetFooter>
          </>
        )}

        {followUp?.kind === 'form' && (
          <form
            className="flex min-h-0 flex-1 flex-col"
            onSubmit={(e) => {
              e.preventDefault()
              void submitPayload(formValues)
            }}
          >
            <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
              <SchemaFormRenderer
                sections={[
                  {
                    id: 'followup',
                    title: followUp.title,
                    description: followUp.description,
                    fields: followUp.fields ?? [],
                  },
                ]}
                values={formValues}
                onChange={(name, val) => setFormValues((prev) => ({ ...prev, [name]: val }))}
              />
            </div>
            <SheetFooter className="flex-row items-center justify-end gap-2 border-t pt-3">
              <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
                取消
              </Button>
              {followUp.submit_action_id && (
                <Button type="submit" disabled={submitting}>
                  {submitting && <Spinner data-icon="inline-start" />}
                  {followUp.submit_label || '确认'}
                </Button>
              )}
            </SheetFooter>
          </form>
        )}

        {followUp?.kind === 'copy_text' && (
          <>
            <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-4 py-4">
              <Textarea
                readOnly
                value={followUp.copy_text ?? ''}
                className="min-h-48 font-mono text-xs"
              />
            </div>
            <SheetFooter className="flex-row items-center justify-end gap-2 border-t pt-3">
              <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
                关闭
              </Button>
              <Button type="button" onClick={() => void handleCopy()}>
                <CopyIcon data-icon="inline-start" />
                复制内容
              </Button>
            </SheetFooter>
          </>
        )}
      </SheetContent>
    </Sheet>
  )
}

interface ActionInputSheetProps {
  open: boolean
  account: AccountDTO | null
  action: AccountActionSpec | null
  onOpenChange: (open: boolean) => void
  onSubmit: (
    account: AccountDTO,
    actionId: string,
    params: Record<string, unknown>,
  ) => Promise<void>
}

export function ActionInputSheet({
  open,
  account,
  action,
  onOpenChange,
  onSubmit,
}: ActionInputSheetProps) {
  const [values, setValues] = useState<Record<string, unknown>>({})
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (!open || !action) {
      setValues({})
      return
    }
    const defaults: Record<string, unknown> = {}
    for (const f of action.input_fields ?? []) {
      if (f.default !== undefined) defaults[f.name] = f.default
    }
    setValues(defaults)
  }, [open, action])

  return (
    <Sheet open={open && account !== null && action !== null} onOpenChange={onOpenChange}>
      <SheetContent size="md" className="flex flex-col">
        <SheetHeader>
          <SheetTitle>{action?.label || '执行动作'}</SheetTitle>
          <SheetDescription>
            {action?.description || '填写参数后执行该账号动作。'}
          </SheetDescription>
        </SheetHeader>
        <form
          className="flex min-h-0 flex-1 flex-col"
          onSubmit={async (e) => {
            e.preventDefault()
            if (!account || !action) return
            setSubmitting(true)
            try {
              await onSubmit(account, action.id, values)
              onOpenChange(false)
            } finally {
              setSubmitting(false)
            }
          }}
        >
          <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
            <SchemaFormRenderer
              sections={[
                {
                  id: 'action-input',
                  title: action?.label || '参数',
                  fields: action?.input_fields ?? [],
                },
              ]}
              values={values}
              onChange={(name, val) => setValues((prev) => ({ ...prev, [name]: val }))}
            />
          </div>
          <SheetFooter className="flex-row items-center justify-end gap-2 border-t pt-3">
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              取消
            </Button>
            <Button type="submit" disabled={submitting}>
              {submitting && <Spinner data-icon="inline-start" />}
              {action?.submit_label || '执行'}
            </Button>
          </SheetFooter>
        </form>
      </SheetContent>
    </Sheet>
  )
}
