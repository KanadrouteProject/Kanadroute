import { useMemo, useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import { Spinner } from '@/components/ui/spinner'
import { apiFetch } from '@/lib/api'

export interface UpstreamModelOption {
  id: string
  display_name?: string
  description?: string
  already_added?: boolean
}

interface UpstreamModelPickerProps {
  open: boolean
  accountId: string | null
  accountLabel?: string
  models: UpstreamModelOption[]
  onOpenChange: (open: boolean) => void
  onAdded: () => void
}

export function UpstreamModelPicker({
  open,
  accountId,
  accountLabel,
  models,
  onOpenChange,
  onAdded,
}: UpstreamModelPickerProps) {
  const selectable = useMemo(() => models.filter((m) => !m.already_added), [models])
  const [selected, setSelected] = useState<string[]>([])
  const [saving, setSaving] = useState(false)

  const toggle = (id: string, checked: boolean) => {
    setSelected((prev) => (checked ? [...prev, id] : prev.filter((x) => x !== id)))
  }

  const addModels = async (ids: string[]) => {
    if (!accountId || ids.length === 0) return
    setSaving(true)
    try {
      const res = await apiFetch<{ ok: boolean; message: string }>(
        `/api/accounts/${accountId}/actions/add_models`,
        { method: 'POST', body: JSON.stringify({ models: ids }) },
      )
      if (!res.ok) {
        toast.error(res.message || '添加模型失败')
        return
      }
      toast.success(res.message || '已添加所选模型')
      onOpenChange(false)
      setSelected([])
      onAdded()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '添加模型失败')
    } finally {
      setSaving(false)
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) setSelected([])
        onOpenChange(next)
      }}
    >
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>从上游获取</DialogTitle>
          <DialogDescription>
            {accountLabel ? `账号 ${accountLabel} 的上游模型。` : ''}
            勾选后才会加入目录，不会自动导入全部结果。
          </DialogDescription>
        </DialogHeader>
        {models.length === 0 ? (
          <Empty>
            <EmptyHeader>
              <EmptyTitle>没有可添加的模型</EmptyTitle>
              <EmptyDescription>上游没有返回模型列表。</EmptyDescription>
            </EmptyHeader>
          </Empty>
        ) : (
          <div className="flex max-h-80 flex-col gap-2 overflow-y-auto">
            {models.map((model) => {
              const disabled = Boolean(model.already_added)
              return (
                <label
                  key={model.id}
                  className="flex items-start gap-2 rounded-md border px-3 py-2"
                >
                  <Checkbox
                    checked={disabled || selected.includes(model.id)}
                    disabled={disabled}
                    onCheckedChange={(chk) => toggle(model.id, Boolean(chk))}
                  />
                  <span className="flex min-w-0 flex-col">
                    <span className="truncate font-medium">{model.display_name || model.id}</span>
                    <span className="truncate font-mono text-xs text-muted-foreground">{model.id}</span>
                    {disabled && <span className="text-xs text-muted-foreground">已添加</span>}
                  </span>
                </label>
              )
            })}
          </div>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            取消
          </Button>
          <Button
            type="button"
            variant="outline"
            disabled={saving || selectable.length === 0}
            onClick={() => void addModels(selectable.map((m) => m.id))}
          >
            添加全部未导入
          </Button>
          <Button
            type="button"
            disabled={saving || selected.length === 0}
            onClick={() => void addModels(selected)}
          >
            {saving && <Spinner data-icon="inline-start" />}
            添加所选
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
