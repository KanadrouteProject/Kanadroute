import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Spinner } from '@/components/ui/spinner'
import { apiFetch } from '@/lib/api'
import type { AccountDTO, DetailSection } from '@/types'

interface AccountDetailMetaFieldsProps {
  account: AccountDTO
  idPrefix: string
  onSaved: (account: AccountDTO, detailSections?: DetailSection[]) => Promise<void> | void
}

export function AccountDetailMetaFields({
  account,
  idPrefix,
  onSaved,
}: AccountDetailMetaFieldsProps) {
  const [aliasDraft, setAliasDraft] = useState(account.alias || '')
  const [savingAlias, setSavingAlias] = useState(false)
  const [concurrencyDraft, setConcurrencyDraft] = useState(String(account.concurrency_limit ?? 0))
  const [savingConcurrency, setSavingConcurrency] = useState(false)

  useEffect(() => {
    setAliasDraft(account.alias || '')
    setConcurrencyDraft(String(account.concurrency_limit ?? 0))
  }, [account.id, account.alias, account.concurrency_limit])

  const effectiveLimit = account.effective_concurrency_limit ?? account.concurrency_limit

  return (
    <div className="flex flex-col gap-4">
      <Field>
        <FieldLabel htmlFor={`${idPrefix}-alias`}>账号别名</FieldLabel>
        <div className="flex items-center gap-2">
          <Input
            id={`${idPrefix}-alias`}
            value={aliasDraft}
            onChange={(e) => setAliasDraft(e.target.value)}
            placeholder="便于识别的备注名称"
          />
          <Button
            size="sm"
            disabled={savingAlias}
            onClick={async () => {
              setSavingAlias(true)
              try {
                const res = await apiFetch<{ account: AccountDTO }>(`/api/accounts/${account.id}`, {
                  method: 'PATCH',
                  body: JSON.stringify({ alias: aliasDraft }),
                })
                toast.success('别名已保存')
                await onSaved(res.account)
              } catch (err) {
                toast.error(err instanceof Error ? err.message : '保存别名失败')
              } finally {
                setSavingAlias(false)
              }
            }}
          >
            {savingAlias && <Spinner data-icon="inline-start" />}
            保存别名
          </Button>
        </div>
      </Field>
      <Field>
        <FieldLabel htmlFor={`${idPrefix}-concurrency`}>单账号并发上限</FieldLabel>
        <div className="flex items-center gap-2">
          <Input
            id={`${idPrefix}-concurrency`}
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
              setSavingConcurrency(true)
              try {
                const nextLimit = Math.max(0, Math.floor(Number(concurrencyDraft) || 0))
                await apiFetch<{ account: AccountDTO }>(`/api/accounts/${account.id}`, {
                  method: 'PATCH',
                  body: JSON.stringify({ concurrency_limit: nextLimit }),
                })
                const detailRes = await apiFetch<{ account: AccountDTO; detail_sections: DetailSection[] }>(
                  `/api/accounts/${account.id}`,
                )
                setConcurrencyDraft(String(detailRes.account.concurrency_limit ?? 0))
                toast.success('单账号并发上限已保存')
                await onSaved(detailRes.account, detailRes.detail_sections)
              } catch (err) {
                toast.error(err instanceof Error ? err.message : '保存并发上限失败')
              } finally {
                setSavingConcurrency(false)
              }
            }}
          >
            {savingConcurrency && <Spinner data-icon="inline-start" />}
            保存并发
          </Button>
        </div>
        <FieldDescription>
          0 表示跟随插件默认（当前生效：{effectiveLimit > 0 ? effectiveLimit : '不限'}）。
        </FieldDescription>
      </Field>
    </div>
  )
}
