import { useEffect, useMemo, useRef, useState } from 'react'
import {
  ChevronDownIcon,
  FileJson2Icon,
  UploadCloudIcon,
  UploadIcon,
  XIcon,
} from 'lucide-react'
import { toast } from 'sonner'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from '@/components/ui/collapsible'
import { Combobox } from '@/components/ui/combobox'
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet'
import { Spinner } from '@/components/ui/spinner'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { SchemaFormRenderer } from '@/components/plugins/SchemaFormRenderer'
import { apiFetch } from '@/lib/api'
import { cn } from '@/lib/utils'
import type {
  AccountDTO,
  CredentialImportFormat,
  ImportAccountsResponse,
  PluginDTO,
} from '@/types'

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

export function getImportFormatsForPlugin(
  plugin: PluginDTO | undefined,
  { reauthOnly = false }: { reauthOnly?: boolean } = {},
): CredentialImportFormat[] {
  const list = plugin?.ui_schema?.import_formats ?? []
  return reauthOnly ? list.filter((f) => f.supports_reauth) : list
}

export interface CredentialImportPanelProps {
  plugins: PluginDTO[]
  defaultPluginId?: string
  lockedPluginId?: string
  reauthAccount?: AccountDTO | null
  active?: boolean
  inSheet?: boolean
  onSuccess: (res: ImportAccountsResponse) => void
  onClose?: () => void
}

export function CredentialImportPanel({
  plugins,
  defaultPluginId,
  lockedPluginId,
  reauthAccount,
  active = true,
  inSheet = false,
  onSuccess,
  onClose,
}: CredentialImportPanelProps) {
  const reauthOnly = Boolean(reauthAccount)
  const effectiveLockedPluginId = reauthAccount?.plugin_id || lockedPluginId

  const usable = useMemo(
    () =>
      plugins.filter((p) => getImportFormatsForPlugin(p, { reauthOnly }).length > 0),
    [plugins, reauthOnly],
  )

  const [pluginId, setPluginId] = useState(
    effectiveLockedPluginId || defaultPluginId || usable[0]?.id || '',
  )
  const selectedPlugin =
    usable.find((p) => p.id === (effectiveLockedPluginId || pluginId)) || usable[0]
  const formats = useMemo(
    () => getImportFormatsForPlugin(selectedPlugin, { reauthOnly }),
    [selectedPlugin, reauthOnly],
  )
  const [formatId, setFormatId] = useState(formats[0]?.id || '')
  const activeFormat = formats.find((f) => f.id === formatId) || formats[0]

  const [region, setRegion] = useState(
    reauthAccount?.region || activeFormat?.regions?.[0] || 'default',
  )
  const [inputTab, setInputTab] = useState<'file' | 'paste'>('file')
  const [files, setFiles] = useState<File[]>([])
  const [rawText, setRawText] = useState('')
  const [params, setParams] = useState<Record<string, unknown>>({})
  const [dragging, setDragging] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [exampleOpen, setExampleOpen] = useState(false)
  const [errorSummary, setErrorSummary] = useState<Array<{ index?: number; alias?: string; error: string }>>([])
  const [lastImportedCount, setLastImportedCount] = useState<number | null>(null)
  const fileInputRef = useRef<HTMLInputElement | null>(null)

  useEffect(() => {
    if (!active) return
    const nextPid = effectiveLockedPluginId || defaultPluginId || usable[0]?.id || ''
    setPluginId(nextPid)
    const p = usable.find((x) => x.id === nextPid) || usable[0]
    const fmts = getImportFormatsForPlugin(p, { reauthOnly })
    const firstFmt = fmts[0]
    setFormatId(firstFmt?.id || '')
    setRegion(reauthAccount?.region || firstFmt?.regions?.[0] || 'default')
    setInputTab(firstFmt?.input_mode === 'paste_only' ? 'paste' : 'file')
    setFiles([])
    setRawText('')
    setParams({})
    setExampleOpen(false)
    setErrorSummary([])
    setLastImportedCount(null)
  }, [active, effectiveLockedPluginId, defaultPluginId, reauthAccount?.id, reauthOnly])

  useEffect(() => {
    if (!activeFormat) return
    if (!activeFormat.regions.includes(region)) {
      setRegion(reauthAccount?.region || activeFormat.regions[0] || 'default')
    }
    if (activeFormat.input_mode === 'file_only') setInputTab('file')
    else if (activeFormat.input_mode === 'paste_only') setInputTab('paste')
    setFiles([])
    setRawText('')
    setParams({})
    setExampleOpen(false)
    setErrorSummary([])
    setLastImportedCount(null)
  }, [activeFormat?.id, selectedPlugin?.id])

  const allowMultiple = Boolean(activeFormat?.multiple && !reauthAccount)

  const appendFiles = (incoming: FileList | File[]) => {
    const arr = Array.from(incoming)
    if (arr.length === 0) return
    if (!allowMultiple) {
      setFiles([arr[0]])
      return
    }
    setFiles((prev) => {
      const seen = new Set(prev.map((f) => `${f.name}:${f.size}:${f.lastModified}`))
      const merged = [...prev]
      for (const f of arr) {
        const key = `${f.name}:${f.size}:${f.lastModified}`
        if (!seen.has(key)) {
          seen.add(key)
          merged.push(f)
        }
      }
      return merged
    })
  }

  const removeFile = (index: number) => {
    setFiles((prev) => prev.filter((_, i) => i !== index))
  }

  const canSubmit = useMemo(() => {
    if (!selectedPlugin || !activeFormat || submitting) return false
    if (activeFormat.input_mode === 'form') return true
    const mode = activeFormat.input_mode === 'file_only' ? 'file' : activeFormat.input_mode === 'paste_only' ? 'paste' : inputTab
    if (mode === 'file') return files.length > 0
    return rawText.trim().length > 0
  }, [selectedPlugin, activeFormat, submitting, inputTab, files.length, rawText])

  const handleSubmit = async () => {
    if (!selectedPlugin || !activeFormat) return
    setSubmitting(true)
    setErrorSummary([])
    setLastImportedCount(null)
    try {
      const endpoint = `/api/accounts/${selectedPlugin.id}/import/${activeFormat.id}`
      const mode =
        activeFormat.input_mode === 'form'
          ? 'form'
          : activeFormat.input_mode === 'file_only'
            ? 'file'
            : activeFormat.input_mode === 'paste_only'
              ? 'paste'
              : inputTab

      let res: ImportAccountsResponse
      if (mode === 'file') {
        if (files.length === 0) {
          toast.error('请先选择至少一个凭据文件')
          return
        }
        const formData = new FormData()
        for (const file of files) {
          formData.append('files', file)
        }
        if (region) formData.append('region', region)
        if (reauthAccount?.id) formData.append('reauth_account_id', reauthAccount.id)
        if (Object.keys(params).length > 0) {
          formData.append('params', JSON.stringify(params))
        }
        res = await apiFetch<ImportAccountsResponse>(endpoint, {
          method: 'POST',
          body: formData,
        })
      } else if (mode === 'paste') {
        if (!rawText.trim()) {
          toast.error('请先粘贴凭据内容')
          return
        }
        res = await apiFetch<ImportAccountsResponse>(endpoint, {
          method: 'POST',
          body: JSON.stringify({
            raw_text: rawText.trim(),
            region,
            reauth_account_id: reauthAccount?.id || undefined,
            params,
          }),
        })
      } else {
        res = await apiFetch<ImportAccountsResponse>(endpoint, {
          method: 'POST',
          body: JSON.stringify({
            ...params,
            params,
            region,
            reauth_account_id: reauthAccount?.id || undefined,
          }),
        })
      }

      if (res.errors && res.errors.length > 0) {
        setLastImportedCount(res.imported)
        setErrorSummary(res.errors)
        toast.warning(`已导入 ${res.imported} 个账号，${res.errors.length} 个失败`)
        onSuccess(res)
        return
      }

      toast.success(
        reauthAccount ? '账号凭据已更新' : `已成功导入 ${res.imported} 个账号`,
      )
      onSuccess(res)
      onClose?.()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '导入凭据失败')
    } finally {
      setSubmitting(false)
    }
  }

  const renderFilePicker = () => {
    if (!activeFormat) return null
    return (
      <div className="flex flex-col gap-3">
        <input
          ref={fileInputRef}
          type="file"
          className="sr-only"
          accept={activeFormat.accept || '.json'}
          multiple={allowMultiple}
          onChange={(e) => {
            if (e.target.files) appendFiles(e.target.files)
            e.target.value = ''
          }}
        />
        <button
          type="button"
          onClick={() => fileInputRef.current?.click()}
          onDragOver={(e) => {
            e.preventDefault()
            setDragging(true)
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault()
            setDragging(false)
            if (e.dataTransfer.files) appendFiles(e.dataTransfer.files)
          }}
          className={cn(
            'flex flex-col items-center justify-center gap-2 rounded-lg border border-dashed px-4 py-8 text-center transition-colors focus-visible:outline-2 focus-visible:outline-ring',
            dragging ? 'border-primary bg-primary/5' : 'border-border hover:bg-muted/40',
          )}
        >
          <UploadCloudIcon className="size-7 text-muted-foreground" />
          <div className="flex flex-col gap-1">
            <span className="text-sm font-medium">
              {allowMultiple ? '点击选择或拖入一个或多个凭据文件' : '点击选择或拖入凭据文件'}
            </span>
            <span className="text-xs text-muted-foreground">
              支持格式：{activeFormat.accept || '.json'}（单次最多 50 个文件，总计不超过 10 MiB）
            </span>
          </div>
        </button>

        {files.length > 0 && (
          <div className="flex flex-col gap-2">
            <div className="flex items-center justify-between text-xs text-muted-foreground">
              <span className="tabular-nums">已选择 {files.length} 个文件</span>
              <Button type="button" variant="ghost" size="xs" onClick={() => setFiles([])}>
                清空列表
              </Button>
            </div>
            <div className="flex flex-col gap-1.5">
              {files.map((file, idx) => (
                <div
                  key={`${file.name}-${file.size}-${idx}`}
                  className="flex items-center justify-between gap-2 rounded-md border bg-muted/20 px-3 py-2"
                >
                  <div className="flex min-w-0 items-center gap-2">
                    <FileJson2Icon className="size-4 shrink-0 text-muted-foreground" />
                    <span className="truncate font-mono text-xs">{file.name}</span>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <Badge variant="outline" className="font-mono text-[0.6875rem] tabular-nums">
                      {formatFileSize(file.size)}
                    </Badge>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-xs"
                      aria-label={`移除 ${file.name}`}
                      onClick={() => removeFile(idx)}
                    >
                      <XIcon />
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    )
  }

  const renderPasteBox = () => {
    if (!activeFormat) return null
    return (
      <div className="flex flex-col gap-3">
        <Field>
          <FieldLabel htmlFor="credential-import-paste">凭据内容</FieldLabel>
          <Textarea
            id="credential-import-paste"
            rows={8}
            spellCheck={false}
            className="min-h-40 font-mono text-xs"
            placeholder={activeFormat.placeholder || '粘贴导出的凭据 JSON 内容...'}
            value={rawText}
            onChange={(e) => setRawText(e.target.value)}
          />
          <FieldDescription>
            {reauthAccount
              ? '请粘贴该账号对应的单条凭据内容，导入后将覆盖旧凭据并清除重登标记。'
              : '支持粘贴单条凭据对象、账号数组或插件导出的完整 JSON 内容。'}
          </FieldDescription>
        </Field>

        {activeFormat.example && (
          <Collapsible open={exampleOpen} onOpenChange={setExampleOpen}>
            <CollapsibleTrigger asChild>
              <Button type="button" variant="ghost" size="sm" className="w-fit px-2">
                <ChevronDownIcon
                  data-icon="inline-start"
                  className={cn('transition-transform', exampleOpen && 'rotate-180')}
                />
                {exampleOpen ? '收起格式示例' : '查看格式示例'}
              </Button>
            </CollapsibleTrigger>
            <CollapsibleContent className="pt-2">
              <pre className="overflow-x-auto rounded-md border bg-muted/40 p-3 font-mono text-xs text-muted-foreground">
                {activeFormat.example}
              </pre>
            </CollapsibleContent>
          </Collapsible>
        )}
      </div>
    )
  }

  const actions = (
    <>
      {onClose && (
        <Button type="button" variant="outline" onClick={onClose}>
          关闭
        </Button>
      )}
      <Button type="button" disabled={!canSubmit} onClick={() => void handleSubmit()}>
        {submitting ? <Spinner data-icon="inline-start" /> : <UploadIcon data-icon="inline-start" />}
        {reauthAccount ? '导入并更新凭据' : '开始导入'}
      </Button>
    </>
  )

  if (usable.length === 0) {
    return (
      <div className="flex min-h-0 flex-1 flex-col">
        <div className="flex flex-1 items-center justify-center px-4 py-8">
          <Empty>
            <EmptyHeader>
              <EmptyTitle>暂无可用的凭据导入格式</EmptyTitle>
              <EmptyDescription>
                {reauthAccount
                  ? '当前插件未声明支持单账号凭据替换的导入格式。'
                  : '当前已启用插件均未声明凭据导入格式。'}
              </EmptyDescription>
            </EmptyHeader>
          </Empty>
        </div>
        {inSheet ? (
          <SheetFooter className="flex-row justify-end gap-2 border-t pt-3">{onClose && <Button type="button" variant="outline" onClick={onClose}>关闭</Button>}</SheetFooter>
        ) : (
          onClose && <div className="flex justify-end gap-2 border-t px-4 py-3">{onClose && <Button type="button" variant="outline" onClick={onClose}>关闭</Button>}</div>
        )}
      </div>
    )
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 py-4">
        {reauthAccount && (
          <Alert>
            <AlertTitle>替换现有账号凭据</AlertTitle>
            <AlertDescription>
              目标账号：{reauthAccount.alias || reauthAccount.external_uid || reauthAccount.id}
              （仅允许导入 1 条记录，若账号标识不一致将自动拒绝覆盖）。
            </AlertDescription>
          </Alert>
        )}

        {!effectiveLockedPluginId && (
          <Field>
            <FieldLabel>目标插件</FieldLabel>
            <Combobox
              value={selectedPlugin?.id || ''}
              onValueChange={(nextPid) => {
                setPluginId(nextPid)
                const p = usable.find((x) => x.id === nextPid)
                const firstFmt = getImportFormatsForPlugin(p, { reauthOnly })[0]
                setFormatId(firstFmt?.id || '')
              }}
              placeholder="选择插件"
              searchPlaceholder="搜索插件..."
              options={usable.map((p) => ({
                value: p.id,
                label: `${p.name} (${p.id})`,
              }))}
            />
          </Field>
        )}

        {formats.length > 1 && (
          <Tabs value={activeFormat?.id} onValueChange={setFormatId} className="flex flex-col gap-4">
            <TabsList className="w-full justify-start overflow-x-auto">
              {formats.map((f) => (
                <TabsTrigger key={f.id} value={f.id}>
                  {f.label}
                </TabsTrigger>
              ))}
            </TabsList>
          </Tabs>
        )}

        {activeFormat && (
          <div className="flex flex-col gap-4">
            {activeFormat.description && (
              <Alert>
                <AlertTitle>{activeFormat.label}</AlertTitle>
                <AlertDescription>{activeFormat.description}</AlertDescription>
              </Alert>
            )}

            {activeFormat.regions.length > 1 && (
              <Field>
                <FieldLabel>默认区域</FieldLabel>
                <Combobox
                  value={region}
                  onValueChange={setRegion}
                  searchable={false}
                  options={activeFormat.regions.map((r) => ({
                    value: r,
                    label: r.toUpperCase(),
                  }))}
                />
                <FieldDescription>
                  若凭据内容本身已包含区域或域名信息，将优先以凭据内容为准。
                </FieldDescription>
              </Field>
            )}

            {activeFormat.input_mode === 'file_or_paste' && (
              <Tabs
                value={inputTab}
                onValueChange={(v) => setInputTab(v === 'paste' ? 'paste' : 'file')}
                className="flex flex-col gap-3"
              >
                <TabsList className="grid w-full grid-cols-2">
                  <TabsTrigger value="file">上传文件</TabsTrigger>
                  <TabsTrigger value="paste">粘贴内容</TabsTrigger>
                </TabsList>
                <TabsContent value="file" className="mt-0">
                  {renderFilePicker()}
                </TabsContent>
                <TabsContent value="paste" className="mt-0">
                  {renderPasteBox()}
                </TabsContent>
              </Tabs>
            )}

            {activeFormat.input_mode === 'file_only' && renderFilePicker()}
            {activeFormat.input_mode === 'paste_only' && renderPasteBox()}

            {activeFormat.fields.length > 0 && (
              <SchemaFormRenderer
                sections={[
                  {
                    id: 'import-params',
                    title: activeFormat.input_mode === 'form' ? activeFormat.label : '附加选项',
                    fields: activeFormat.fields,
                  },
                ]}
                values={params}
                onChange={(name, val) => setParams((prev) => ({ ...prev, [name]: val }))}
              />
            )}

            {errorSummary.length > 0 && (
              <Alert variant="destructive">
                <AlertTitle>
                  部分记录导入失败（成功 {lastImportedCount ?? 0} 条，失败 {errorSummary.length} 条）
                </AlertTitle>
                <AlertDescription className="flex flex-col gap-1">
                  {errorSummary.map((err, idx) => (
                    <span key={`${err.alias || idx}-${idx}`} className="text-xs break-all">
                      {err.alias ? `「${err.alias}」：` : ''}
                      {err.error}
                    </span>
                  ))}
                </AlertDescription>
              </Alert>
            )}
          </div>
        )}
      </div>

      {inSheet ? (
        <SheetFooter className="flex-row justify-end gap-2 border-t pt-3">{actions}</SheetFooter>
      ) : (
        <div className="flex flex-row justify-end gap-2 border-t px-4 py-3">{actions}</div>
      )}
    </div>
  )
}

export function CredentialImportSheet({
  open,
  onOpenChange,
  plugins,
  defaultPluginId,
  lockedPluginId,
  reauthAccount,
  onSuccess,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  plugins: PluginDTO[]
  defaultPluginId?: string
  lockedPluginId?: string
  reauthAccount?: AccountDTO | null
  onSuccess: (res: ImportAccountsResponse) => void
}) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="flex flex-col">
        <SheetHeader>
          <SheetTitle>{reauthAccount ? '导入替换凭据' : '导入登录凭据'}</SheetTitle>
          <SheetDescription>
            {reauthAccount
              ? '上传或粘贴新凭据以恢复该账号的登录状态。'
              : '上传凭据文件或直接粘贴 JSON 内容，快速批量接入上游账号。'}
          </SheetDescription>
        </SheetHeader>
        <CredentialImportPanel
          plugins={plugins}
          defaultPluginId={defaultPluginId}
          lockedPluginId={lockedPluginId}
          reauthAccount={reauthAccount}
          active={open}
          inSheet
          onSuccess={onSuccess}
          onClose={() => onOpenChange(false)}
        />
      </SheetContent>
    </Sheet>
  )
}
