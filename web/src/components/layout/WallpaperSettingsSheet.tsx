import { useEffect, useRef, useState } from 'react'
import {
  ArrowDownIcon,
  ArrowUpIcon,
  EyeIcon,
  PlusIcon,
  RotateCcwIcon,
  Trash2Icon,
  UploadIcon,
} from 'lucide-react'
import { toast } from 'sonner'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { Switch } from '@/components/ui/switch'
import { Slider } from '@/components/ui/slider'
import { Separator } from '@/components/ui/separator'
import { Spinner } from '@/components/ui/spinner'
import {
  Field,
  FieldDescription,
  FieldGroup,
  FieldLabel,
} from '@/components/ui/field'
import { Combobox } from '@/components/ui/combobox'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import {
  DEFAULT_AUTH_WALLPAPERS,
  WallpaperBackdrop,
} from '@/components/layout/WallpaperBackdrop'
import { useAuth } from '@/context/auth'
import { apiFetch } from '@/lib/api'
import { cn } from '@/lib/utils'
import type { AuthWallpapersConfig, WallpaperItemDTO } from '@/types'

interface WallpaperSettingsSheetProps {
  open?: boolean
  onOpenChange?: (open: boolean) => void
  embedded?: boolean
}

function sourceBadgeLabel(item: WallpaperItemDTO): string {
  if (item.builtin) return '默认'
  if (item.url.startsWith('/api/wallpapers/files/')) return '已上传'
  return '外链'
}

export function WallpaperSettingsSheet({
  open = true,
  onOpenChange,
  embedded = false,
}: WallpaperSettingsSheetProps) {
  const { refresh } = useAuth()
  const [config, setConfig] = useState<AuthWallpapersConfig>(DEFAULT_AUTH_WALLPAPERS)
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [previewIndex, setPreviewIndex] = useState(0)
  const [previewMode, setPreviewMode] = useState<'ltr' | 'radial'>('ltr')
  const [newUrl, setNewUrl] = useState('')
  const [newLabel, setNewLabel] = useState('')
  const fileRef = useRef<HTMLInputElement>(null)

  const loadConfig = async () => {
    setLoading(true)
    try {
      const res = await apiFetch<AuthWallpapersConfig>('/api/system/wallpapers')
      setConfig(res)
      setPreviewIndex(0)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '加载壁纸配置失败')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (open || embedded) {
      void loadConfig()
    }
  }, [open])

  const handleUploadFiles = async (files: FileList | null) => {
    if (!files || files.length === 0) return
    setUploading(true)
    try {
      let latest = config
      let addedCount = 0
      for (const file of Array.from(files)) {
        const fd = new FormData()
        fd.append('file', file)
        const res = await apiFetch<{ item: WallpaperItemDTO; config: AuthWallpapersConfig }>(
          '/api/system/wallpapers/upload',
          { method: 'POST', body: fd },
        )
        latest = res.config
        addedCount += 1
      }
      setConfig(latest)
      setPreviewIndex(Math.max(0, latest.items.length - 1))
      await refresh()
      toast.success(`已上传 ${addedCount} 张壁纸`)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '壁纸上传失败')
    } finally {
      setUploading(false)
      if (fileRef.current) fileRef.current.value = ''
    }
  }

  const handleAddUrl = (e: React.FormEvent) => {
    e.preventDefault()
    const url = newUrl.trim()
    if (!url || (!url.startsWith('/') && !url.startsWith('http://') && !url.startsWith('https://'))) {
      toast.error('请输入以 http://、https:// 或 / 开头的图片地址')
      return
    }
    if (config.items.length >= 20) {
      toast.error('最多支持配置 20 张轮换壁纸')
      return
    }
    const item: WallpaperItemDTO = {
      id: `url-${Date.now().toString(36)}`,
      url,
      label: newLabel.trim() || `自定义壁纸 ${config.items.length + 1}`,
      builtin: false,
    }
    const nextItems = [...config.items, item]
    setConfig((prev) => ({ ...prev, items: nextItems }))
    setPreviewIndex(nextItems.length - 1)
    setNewUrl('')
    setNewLabel('')
  }

  const moveItem = (index: number, delta: -1 | 1) => {
    const target = index + delta
    if (target < 0 || target >= config.items.length) return
    const next = [...config.items]
    const [picked] = next.splice(index, 1)
    next.splice(target, 0, picked)
    setConfig((prev) => ({ ...prev, items: next }))
    setPreviewIndex(target)
  }

  const removeItem = (index: number) => {
    if (config.items.length <= 1) {
      toast.error('至少需要保留 1 张壁纸')
      return
    }
    const next = config.items.filter((_, idx) => idx !== index)
    setConfig((prev) => ({ ...prev, items: next }))
    setPreviewIndex((prev) => Math.max(0, Math.min(prev, next.length - 1)))
  }

  const handleSave = async () => {
    setSaving(true)
    try {
      const saved = await apiFetch<AuthWallpapersConfig>('/api/system/wallpapers', {
        method: 'PUT',
        body: JSON.stringify(config),
      })
      setConfig(saved)
      await refresh()
      toast.success('登录壁纸配置已保存')
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '保存失败')
    } finally {
      setSaving(false)
    }
  }

  const handleReset = async () => {
    setSaving(true)
    try {
      const defaults = await apiFetch<AuthWallpapersConfig>('/api/system/wallpapers/reset', {
        method: 'POST',
      })
      setConfig(defaults)
      setPreviewIndex(0)
      await refresh()
      toast.success('已恢复默认壁纸')
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '重置失败')
    } finally {
      setSaving(false)
    }
  }

  const body = (
    <>
        <div className={embedded ? 'flex flex-col gap-5' : 'flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto px-4 py-4'}>
          {loading ? (
            <div className="flex h-40 items-center justify-center">
              <Spinner />
            </div>
          ) : (
            <>
              {/* Live preview */}
              <div className="flex flex-col gap-2">
                <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
                  <ToggleGroup
                    type="single"
                    size="sm"
                    variant="outline"
                    value={previewMode}
                    onValueChange={(v) => v && setPreviewMode(v as 'ltr' | 'radial')}
                  >
                    <ToggleGroupItem value="ltr">桌面左→右</ToggleGroupItem>
                    <ToggleGroupItem value="radial">手机外→里</ToggleGroupItem>
                  </ToggleGroup>
                  <span className="tabular-nums">高斯模糊 {config.blur_strength}px</span>
                </div>
                <div className="relative aspect-video w-full overflow-hidden rounded-lg border">
                  <WallpaperBackdrop
                    config={config}
                    activeIndexOverride={previewIndex}
                    blurMode={previewMode}
                    className="size-full"
                  />
                </div>
              </div>

              <Separator />

              {/* Upload & URL add */}
              <div className="flex flex-col gap-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium">
                    壁纸列表 ({config.items.length}/20)
                  </span>
                  <div className="flex items-center gap-2">
                    <input
                      ref={fileRef}
                      type="file"
                      accept=".jpg,.jpeg,.png,.webp,.gif,.avif"
                      multiple
                      className="hidden"
                      onChange={(e) => void handleUploadFiles(e.target.files)}
                    />
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={uploading || config.items.length >= 20}
                      onClick={() => fileRef.current?.click()}
                    >
                      {uploading ? (
                        <Spinner data-icon="inline-start" />
                      ) : (
                        <UploadIcon data-icon="inline-start" />
                      )}
                      上传图片
                    </Button>
                  </div>
                </div>

                <form onSubmit={handleAddUrl} className="flex flex-col gap-2 rounded-lg border bg-muted/30 p-3">
                  <FieldGroup className="gap-2">
                    <Field>
                      <FieldLabel htmlFor="wp-url">添加网络或本地路径壁纸</FieldLabel>
                      <Input
                        id="wp-url"
                        placeholder="https://example.com/wallpaper.jpg"
                        value={newUrl}
                        onChange={(e) => setNewUrl(e.target.value)}
                      />
                    </Field>
                    <div className="flex items-center gap-2">
                      <Input
                        aria-label="壁纸名称（可选）"
                        placeholder="备注名称（可选）"
                        value={newLabel}
                        onChange={(e) => setNewLabel(e.target.value)}
                      />
                      <Button type="submit" variant="secondary" size="sm" className="shrink-0">
                        <PlusIcon data-icon="inline-start" />
                        添加
                      </Button>
                    </div>
                  </FieldGroup>
                </form>

                <div className="flex flex-col gap-2">
                  {config.items.map((item, idx) => {
                    const selected = idx === previewIndex
                    return (
                      <div
                        key={`${item.id}-${idx}`}
                        className={cn(
                          'flex items-center gap-3 rounded-lg border p-2 transition-colors',
                          selected ? 'border-primary/50 bg-accent/40' : 'border-border',
                        )}
                      >
                        <img
                          src={item.url}
                          alt={item.label}
                          loading="lazy"
                          className="size-12 shrink-0 rounded-md object-cover"
                        />
                        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                          <div className="flex items-center gap-1.5">
                            <span className="truncate text-sm font-medium">{item.label}</span>
                            <Badge variant="outline" className="shrink-0 text-[10px]">
                              {sourceBadgeLabel(item)}
                            </Badge>
                          </div>
                          <span className="truncate font-mono text-xs text-muted-foreground">
                            {item.url}
                          </span>
                        </div>
                        <div className="flex shrink-0 items-center gap-0.5">
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon-xs"
                            aria-label="预览此壁纸"
                            onClick={() => setPreviewIndex(idx)}
                          >
                            <EyeIcon />
                          </Button>
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon-xs"
                            aria-label="上移"
                            disabled={idx === 0}
                            onClick={() => moveItem(idx, -1)}
                          >
                            <ArrowUpIcon />
                          </Button>
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon-xs"
                            aria-label="下移"
                            disabled={idx === config.items.length - 1}
                            onClick={() => moveItem(idx, 1)}
                          >
                            <ArrowDownIcon />
                          </Button>
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon-xs"
                            aria-label="删除壁纸"
                            disabled={config.items.length <= 1}
                            onClick={() => removeItem(idx)}
                          >
                            <Trash2Icon />
                          </Button>
                        </div>
                      </div>
                    )
                  })}
                </div>
              </div>

              <Separator />

              {/* Rotation & progressive blur settings */}
              <FieldGroup>
                <Field
                  orientation="horizontal"
                  className="items-center justify-between rounded-lg border p-3"
                >
                  <div>
                    <FieldLabel htmlFor="wp-rotation">多图自动轮换</FieldLabel>
                    <FieldDescription>存在多张壁纸时按间隔平滑淡入淡出切换。</FieldDescription>
                  </div>
                  <Switch
                    id="wp-rotation"
                    checked={config.rotation_enabled}
                    onCheckedChange={(v) =>
                      setConfig((prev) => ({ ...prev, rotation_enabled: v }))
                    }
                  />
                </Field>

                <div className="grid gap-4 sm:grid-cols-2">
                  <Field>
                    <FieldLabel htmlFor="wp-interval">轮换间隔（秒）</FieldLabel>
                    <Input
                      id="wp-interval"
                      type="number"
                      min={3}
                      max={300}
                      value={config.interval_seconds}
                      onChange={(e) =>
                        setConfig((prev) => ({
                          ...prev,
                          interval_seconds: Math.max(3, Math.min(300, Number(e.target.value || 8))),
                        }))
                      }
                    />
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="wp-order">轮换顺序</FieldLabel>
                    <Combobox
                      id="wp-order"
                      searchable={false}
                      value={config.order}
                      onValueChange={(v) =>
                        setConfig((prev) => ({
                          ...prev,
                          order: v as 'sequential' | 'random',
                        }))
                      }
                      options={[
                        { value: 'sequential', label: '顺序轮换' },
                        { value: 'random', label: '随机轮换' },
                      ]}
                    />
                  </Field>
                </div>

                <Field>
                  <div className="flex items-center justify-between">
                    <FieldLabel htmlFor="wp-blur">从左到右渐模糊强度</FieldLabel>
                    <span className="font-mono text-xs text-muted-foreground tabular-nums">
                      {config.blur_strength} px
                    </span>
                  </div>
                  <Slider
                    id="wp-blur"
                    min={0}
                    max={48}
                    step={1}
                    value={[config.blur_strength]}
                    onValueChange={(vals) =>
                      setConfig((prev) => ({ ...prev, blur_strength: vals[0] ?? 6 }))
                    }
                  />
                  <FieldDescription>设为 0 关闭模糊，仅保留右侧柔和融色过渡（手机端认证页使用纯色背景）。</FieldDescription>
                </Field>
              </FieldGroup>
            </>
          )}
        </div>

        <div className="flex flex-row items-center justify-between gap-2 border-t pt-3">
          <Button
            type="button"
            variant="outline"
            disabled={saving}
            onClick={() => void handleReset()}
          >
            <RotateCcwIcon data-icon="inline-start" />
            恢复默认
          </Button>
          <div className="flex items-center gap-2">
            {!embedded && (
              <Button type="button" variant="ghost" onClick={() => onOpenChange?.(false)}>
                关闭
              </Button>
            )}
            <Button type="button" disabled={saving || loading} onClick={() => void handleSave()}>
              {saving && <Spinner data-icon="inline-start" />}
              保存配置
            </Button>
          </div>
        </div>
    </>
  )

  if (embedded) {
    return (
      <div className="flex flex-col gap-4">
        <div>
          <h2 className="text-base font-medium">登录与初始化壁纸</h2>
          <p className="text-sm text-muted-foreground">
            自定义登录页和初始化页壁纸、多图轮换策略与渐模糊强度。
          </p>
        </div>
        {body}
      </div>
    )
  }

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="flex flex-col">
        <SheetHeader>
          <SheetTitle>登录与初始化壁纸</SheetTitle>
          <SheetDescription>
            自定义登录页和初始化页左侧壁纸、多图轮换策略与从左到右渐模糊强度。
          </SheetDescription>
        </SheetHeader>
        {body}
      </SheetContent>
    </Sheet>
  )
}
