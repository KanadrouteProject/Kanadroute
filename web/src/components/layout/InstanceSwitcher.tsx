import { CheckIcon, ServerIcon, Settings2Icon } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { useAuth } from '@/context/auth'
import { useInstances } from '@/context/instances'
import { LOCAL_INSTANCE_ID } from '@/lib/instance'
import { useTransitionNavigate } from '@/lib/view-transition'

function statusLabel(status: string): string {
  if (status === 'online') return '在线'
  if (status === 'offline') return '离线'
  if (status === 'auth_failed') return '密钥无效'
  return '未检测'
}

function statusDotClass(status: string): string {
  if (status === 'online') return 'bg-success'
  if (status === 'auth_failed') return 'bg-warning'
  if (status === 'offline') return 'bg-destructive'
  return 'bg-muted-foreground'
}

export function InstanceSwitcher() {
  const { user } = useAuth()
  const { local, remotes, activeId, activeName, activeRemote, switchInstance } = useInstances()
  const navigate = useTransitionNavigate()
  const isAdmin = user?.role === 'admin' || user?.role === 'root'
  if (!isAdmin) return null

  const currentStatus = activeRemote?.status || local.status || 'online'

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="outline"
          size="sm"
          className="max-w-52 gap-2"
          aria-label={`当前实例：${activeName}`}
        >
          <ServerIcon data-icon="inline-start" />
          <span className="truncate">{activeName}</span>
          <span className={`size-1.5 rounded-full ${statusDotClass(currentStatus)}`} aria-hidden="true" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-64">
        <DropdownMenuLabel>切换管理实例</DropdownMenuLabel>
        <DropdownMenuGroup>
          <DropdownMenuItem onSelect={() => switchInstance(LOCAL_INSTANCE_ID)}>
            <span className={`size-1.5 rounded-full ${statusDotClass('online')}`} aria-hidden="true" />
            <span className="min-w-0 flex-1 truncate">{local.name || '本机'}</span>
            <Badge variant="secondary">本机</Badge>
            {activeId === LOCAL_INSTANCE_ID && <CheckIcon />}
          </DropdownMenuItem>
          {remotes.map((remote) => (
            <DropdownMenuItem key={remote.id} onSelect={() => switchInstance(remote.id)}>
              <span className={`size-1.5 rounded-full ${statusDotClass(remote.status)}`} aria-hidden="true" />
              <span className="min-w-0 flex-1 truncate">{remote.name}</span>
              <span className="text-xs text-muted-foreground">{statusLabel(remote.status)}</span>
              {activeId === remote.id && <CheckIcon />}
            </DropdownMenuItem>
          ))}
        </DropdownMenuGroup>
        <DropdownMenuSeparator />
        <DropdownMenuGroup>
          <DropdownMenuItem onSelect={() => navigate('/admin/system?tab=instances')}>
            <Settings2Icon />
            管理实例与密钥
          </DropdownMenuItem>
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
