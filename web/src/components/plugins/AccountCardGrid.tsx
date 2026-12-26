import type { ReactNode } from 'react'
import { EyeIcon, KeyRoundIcon, MoreHorizontalIcon, Trash2Icon } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Spinner } from '@/components/ui/spinner'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { PluginGlyph } from '@/components/plugins/PluginGlyph'
import { formatDateTime } from '@/lib/format'
import { cn } from '@/lib/utils'
import type { AccountActionSpec, AccountDTO, BuiltinColumnSpec } from '@/types'

export interface AccountCardField {
  key: string
  label: string
  value: string | number | boolean | null | undefined
  format?: 'text' | 'mono' | 'badge' | 'number' | 'datetime' | 'boolean'
  emptyText?: string
}

function readDotPath(obj: Record<string, unknown>, path: string): unknown {
  const parts = path.split('.')
  let cur: unknown = obj
  for (const part of parts) {
    if (cur && typeof cur === 'object' && part in (cur as Record<string, unknown>)) {
      cur = (cur as Record<string, unknown>)[part]
    } else {
      return undefined
    }
  }
  return cur
}

export function buildDefaultAccountFields(account: AccountDTO): AccountCardField[] {
  const effLimit = account.effective_concurrency_limit ?? account.concurrency_limit
  return [
    { key: 'region', label: '区域', value: account.region, format: 'badge' },
    { key: 'kind', label: '类型', value: account.kind, format: 'badge' },
    { key: 'credits_remaining', label: '剩余额度', value: account.credits_remaining, format: 'number' },
    {
      key: 'concurrency',
      label: '当前并发',
      value: `${account.active_requests}/${effLimit > 0 ? effLimit : '∞'}`,
      format: 'mono',
    },
    { key: 'last_checkin', label: '每日签到', value: account.last_checkin, format: 'text' },
    {
      key: 'identity',
      label: '账号标识',
      value: account.email || account.external_uid || account.id,
      format: 'mono',
    },
  ]
}

export function buildColumnAccountFields(
  account: AccountDTO,
  columns: BuiltinColumnSpec[],
): AccountCardField[] {
  if (columns.length === 0) {
    return buildDefaultAccountFields(account)
  }
  const source = account as unknown as Record<string, unknown>
  return columns.slice(0, 6).map((col) => {
    const raw = readDotPath(source, col.key)
    const normalized =
      typeof raw === 'string' || typeof raw === 'number' || typeof raw === 'boolean' || raw === null
        ? raw
        : raw === undefined
          ? undefined
          : String(raw)
    return {
      key: col.key,
      label: col.label,
      value: normalized,
      format: col.format,
      emptyText: col.empty_text,
    }
  })
}

export function getAccountStatusBadge(account: AccountDTO): {
  label: string
  variant: 'destructive' | 'outline' | 'secondary'
} {
  if (account.reauth_required) {
    return { label: '需重登', variant: 'destructive' }
  }
  if (account.manual_disabled || !account.enabled) {
    return { label: '已禁用', variant: 'outline' }
  }
  if (account.cooldown_remaining > 0) {
    return { label: `冷却 ${account.cooldown_remaining}s`, variant: 'outline' }
  }
  return { label: '健康', variant: 'secondary' }
}

function renderFieldValue(field: AccountCardField) {
  const raw = field.value
  if (raw === null || raw === undefined || raw === '') {
    return (
      <span className="block truncate text-xs/5 text-muted-foreground">
        {field.emptyText || '—'}
      </span>
    )
  }
  if (field.format === 'badge') {
    const text = String(raw)
    return (
      <Badge variant="outline" className="max-w-full justify-start" title={text}>
        <span className="min-w-0 truncate">{text}</span>
      </Badge>
    )
  }
  if (field.format === 'boolean') {
    const text = raw ? '是' : '否'
    return (
      <Badge variant={raw ? 'secondary' : 'outline'} className="max-w-full justify-start">
        <span className="min-w-0 truncate">{text}</span>
      </Badge>
    )
  }
  if (field.format === 'number') {
    const n = Number(raw)
    const text = Number.isNaN(n) ? String(raw) : n.toLocaleString('en-US')
    return (
      <span className="block truncate font-mono text-xs/5 font-medium tabular-nums" title={text}>
        {text}
      </span>
    )
  }
  if (field.format === 'mono') {
    const text = String(raw)
    return (
      <span className="block truncate font-mono text-xs/5 tabular-nums" title={text}>
        {text}
      </span>
    )
  }
  if (field.format === 'datetime') {
    const text = formatDateTime(String(raw))
    return (
      <span className="block truncate text-xs/5 text-muted-foreground tabular-nums" title={text}>
        {text}
      </span>
    )
  }
  const text = String(raw)
  return (
    <span className="block truncate text-xs/5 font-medium" title={text}>
      {text}
    </span>
  )
}

export function AccountCardGrid({
  className,
  children,
}: {
  className?: string
  children: ReactNode
}) {
  return (
    <div
      data-slot="account-card-grid"
      className={cn(
        'grid w-full auto-rows-[16.5rem] grid-cols-[repeat(auto-fill,minmax(min(100%,19rem),1fr))] gap-4',
        className,
      )}
    >
      {children}
    </div>
  )
}

export function AccountSelectionBar({
  total,
  selectedCount,
  allSelected,
  onToggleAll,
  onClearSelection,
  idPrefix,
}: {
  total: number
  selectedCount: number
  allSelected: boolean
  onToggleAll: (checked: boolean) => void
  onClearSelection: () => void
  idPrefix: string
}) {
  const checkboxId = `${idPrefix}-select-all`
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
      <div className="flex items-center gap-3">
        <label
          htmlFor={checkboxId}
          className="inline-flex cursor-pointer items-center gap-2 text-foreground select-none"
        >
          <Checkbox
            id={checkboxId}
            checked={allSelected}
            onCheckedChange={(chk) => onToggleAll(Boolean(chk))}
          />
          <span>全选</span>
        </label>
        <span className="tabular-nums">
          {selectedCount > 0 ? `已选 ${selectedCount} / ${total} 个账号` : `共 ${total} 个账号`}
        </span>
      </div>
      {selectedCount > 0 && (
        <Button type="button" variant="ghost" size="xs" onClick={onClearSelection}>
          取消选择
        </Button>
      )}
    </div>
  )
}

export interface AccountCardProps {
  account: AccountDTO
  selected: boolean
  onSelectedChange: (checked: boolean) => void
  fields: AccountCardField[]
  plugin?: { name: string; icon?: string | null; iconUrl?: string | null }
  inlineActions?: AccountActionSpec[]
  busyActionKey?: string | null
  onRunAction?: (action: AccountActionSpec) => void
  onOpenDetail: () => void
  onReauth?: () => void
  onDelete: () => void
}

export function AccountCard({
  account,
  selected,
  onSelectedChange,
  fields,
  plugin,
  inlineActions,
  busyActionKey,
  onRunAction,
  onOpenDetail,
  onReauth,
  onDelete,
}: AccountCardProps) {
  const displayName = account.alias || account.external_uid || account.id
  const subtitle = plugin
    ? `${plugin.name} · ${account.plugin_id}`
    : account.external_uid && account.alias
      ? account.external_uid
      : account.id
  const statusBadge = getAccountStatusBadge(account)
  const visibleActions = (inlineActions ?? []).filter(
    (act) => act.id !== 'add_models' && (!act.region_filter || act.region_filter === account.region),
  )
  const primaryAction = visibleActions[0]
  const overflowActions = visibleActions.slice(1)
  const primaryBusy = primaryAction ? busyActionKey === `${account.id}:${primaryAction.id}` : false
  const anyOverflowBusy = overflowActions.some((act) => busyActionKey === `${account.id}:${act.id}`)

  return (
    <article className="h-full min-w-0">
      <Card
        size="sm"
        className={cn(
          'kr-interactive-card h-full min-w-0 overflow-hidden',
          selected && 'bg-accent/20 ring-2 ring-primary/60',
        )}
      >
        <CardHeader className="flex h-10 shrink-0 items-start gap-2.5">
          <Checkbox
            checked={selected}
            onCheckedChange={(chk) => onSelectedChange(Boolean(chk))}
            aria-label={`选择账号 ${displayName}`}
            className="mt-0.5 shrink-0"
          />
          {plugin && (
            <div className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-muted/70">
              <PluginGlyph
                iconUrl={plugin.iconUrl}
                icon={plugin.icon}
                alt=""
                className="size-4"
              />
            </div>
          )}
          <div className="flex min-w-0 flex-1 flex-col gap-0.5">
            <CardTitle className="min-w-0 text-sm/5 font-semibold">
              <button
                type="button"
                onClick={onOpenDetail}
                title={displayName}
                className="block w-full truncate rounded-xs text-left transition-colors hover:text-primary focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
              >
                {displayName}
              </button>
            </CardTitle>
            <CardDescription className="truncate font-mono text-xs/4" title={subtitle}>
              {subtitle}
            </CardDescription>
          </div>
          <Badge variant={statusBadge.variant} className="mt-0.5 max-w-28 shrink-0">
            <span className="min-w-0 truncate tabular-nums">{statusBadge.label}</span>
          </Badge>
        </CardHeader>

        <CardContent className="min-h-0 flex-1 overflow-hidden">
          <dl className="grid h-full min-h-0 grid-cols-2 grid-rows-3 gap-x-3 gap-y-2 overflow-hidden">
            {fields.slice(0, 6).map((field) => (
              <div
                key={field.key}
                className="flex min-w-0 flex-col justify-center gap-0.5 overflow-hidden"
              >
                <dt className="truncate text-[0.6875rem]/4 text-muted-foreground" title={field.label}>
                  {field.label}
                </dt>
                <dd className="min-w-0 overflow-hidden">{renderFieldValue(field)}</dd>
              </div>
            ))}
          </dl>
        </CardContent>

        <CardFooter className="h-11 shrink-0 items-center justify-between gap-2 px-3 py-0">
          <div className="flex min-w-0 flex-1 items-center gap-1.5">
            {primaryAction ? (
              <>
                <Button
                  variant={primaryAction.variant}
                  size="sm"
                  disabled={primaryBusy}
                  onClick={() => onRunAction?.(primaryAction)}
                  className="max-w-full min-w-0 shrink"
                >
                  {primaryBusy && <Spinner data-icon="inline-start" />}
                  <span className="truncate">{primaryAction.label}</span>
                </Button>
                {overflowActions.length > 0 && (
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button
                        variant="outline"
                        size="icon-sm"
                        disabled={anyOverflowBusy}
                        aria-label={`更多操作（${overflowActions.length}）`}
                      >
                        {anyOverflowBusy ? <Spinner /> : <MoreHorizontalIcon />}
                      </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="start" className="w-44">
                      <DropdownMenuGroup>
                        {overflowActions.map((act) => {
                          const busy = busyActionKey === `${account.id}:${act.id}`
                          return (
                            <DropdownMenuItem
                              key={act.id}
                              variant={act.variant === 'destructive' ? 'destructive' : 'default'}
                              disabled={busy}
                              onSelect={() => onRunAction?.(act)}
                            >
                              {busy && <Spinner />}
                              <span className="truncate">{act.label}</span>
                            </DropdownMenuItem>
                          )
                        })}
                      </DropdownMenuGroup>
                    </DropdownMenuContent>
                  </DropdownMenu>
                )}
              </>
            ) : (
              <Button variant="outline" size="sm" onClick={onOpenDetail}>
                <EyeIcon data-icon="inline-start" />
                详情
              </Button>
            )}
          </div>

          <div className="flex shrink-0 items-center gap-1">
            {account.reauth_required && onReauth && (
              <Button variant="outline" size="sm" onClick={onReauth}>
                <KeyRoundIcon data-icon="inline-start" />
                重登
              </Button>
            )}
            {visibleActions.length > 0 && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    onClick={onOpenDetail}
                    aria-label="详情"
                  >
                    <EyeIcon />
                  </Button>
                </TooltipTrigger>
                <TooltipContent>查看详情</TooltipContent>
              </Tooltip>
            )}
            <Tooltip>
              <TooltipTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  onClick={onDelete}
                  aria-label="删除"
                >
                  <Trash2Icon />
                </Button>
              </TooltipTrigger>
              <TooltipContent>删除账号</TooltipContent>
            </Tooltip>
          </div>
        </CardFooter>
      </Card>
    </article>
  )
}
