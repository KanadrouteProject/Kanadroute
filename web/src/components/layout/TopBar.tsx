import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { SearchIcon } from 'lucide-react'
import { SidebarTrigger } from '@/components/ui/sidebar'
import { Separator } from '@/components/ui/separator'
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from '@/components/ui/breadcrumb'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet'
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command'
import { ThemeToggle } from '@/components/theme-toggle'
import { InstanceSwitcher } from '@/components/layout/InstanceSwitcher'
import { useAuth } from '@/context/auth'
import { useGroups } from '@/context/groups'
import { usePluginNav } from '@/context/plugin-nav'
import { apiFetch } from '@/lib/api'
import { useTransitionNavigate } from '@/lib/view-transition'

const ROUTE_TITLES: Record<string, string> = {
  '/': '概览仪表盘',
  '/playground': '聊天测试',
  '/models': '模型广场',
  '/leaderboard': '使用排行榜',
  '/tokens': 'API 令牌',
  '/logs': '消费日志',
  '/billing': '钱包充值',
  '/admin/plugins': '插件中心',
  '/admin/accounts': '上游账号池',
  '/admin/routing': '路由与降级',
  '/admin/users': '用户管理',
  '/admin/groups': '分组模型配置',
  '/admin/system': '系统设置',
}

export function TopBar() {
  const { user } = useAuth()
  const { groups } = useGroups()
  const { items: pluginNavItems } = usePluginNav()
  const location = useLocation()
  const transitionNavigate = useTransitionNavigate()
  const [cmdOpen, setCmdOpen] = useState(false)
  const [activePlugins, setActivePlugins] = useState<number | null>(null)
  const isAdmin = user?.role === 'admin' || user?.role === 'root'

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setCmdOpen((prev) => !prev)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  useEffect(() => {
    apiFetch<{ plugins_active?: number }>('/healthz')
      .then((d) => setActivePlugins(d.plugins_active ?? 0))
      .catch(() => setActivePlugins(null))
  }, [location.pathname])

  let title = ROUTE_TITLES[location.pathname] || '控制台'
  if (location.pathname.startsWith('/admin/groups/')) {
    const gid = location.pathname.slice('/admin/groups/'.length)
    const found = groups.find((g) => g.id === gid)
    title = found ? `分组模型 · ${found.name}` : '分组模型配置'
  } else if (location.pathname.startsWith('/admin/p/')) {
    const found = pluginNavItems.find((it) => it.path === location.pathname)
    title = found ? found.label : '插件工作台'
  }

  const go = (path: string) => {
    setCmdOpen(false)
    transitionNavigate(path)
  }

  return (
    <header className="sticky top-0 z-20 flex h-14 shrink-0 items-center justify-between gap-4 border-b bg-background/95 px-4 backdrop-blur transition-colors duration-200">
      <div className="flex min-w-0 items-center gap-2">
        <SidebarTrigger />
        <Separator orientation="vertical" className="h-5" />
        <Breadcrumb>
          <BreadcrumbList>
            <BreadcrumbItem>
              <span className="text-muted-foreground">Kanadroute</span>
            </BreadcrumbItem>
            <BreadcrumbSeparator />
            <BreadcrumbItem>
              <BreadcrumbPage>{title}</BreadcrumbPage>
            </BreadcrumbItem>
          </BreadcrumbList>
        </Breadcrumb>
      </div>

      <div className="flex items-center gap-2">
        <Button variant="outline" size="sm" onClick={() => setCmdOpen(true)} className="hidden gap-2 sm:flex">
          <SearchIcon data-icon="inline-start" />
          <span className="text-muted-foreground">快速跳转</span>
          <Badge variant="secondary" className="font-mono text-xs">⌘K</Badge>
        </Button>
        {activePlugins !== null && (
          <Badge variant="outline" className="hidden gap-1.5 sm:flex">
            <span className="kr-status-pulse size-1.5 rounded-full bg-success" />
            <span className="tabular-nums">{activePlugins} 插件在线</span>
          </Badge>
        )}
        <InstanceSwitcher />
        <ThemeToggle />
      </div>

      <Sheet open={cmdOpen} onOpenChange={setCmdOpen}>
        <SheetContent size="md" className="flex flex-col p-0">
          <SheetHeader className="border-b px-4 py-3">
            <SheetTitle>快速跳转</SheetTitle>
            <SheetDescription>搜索工作台与运营控制台页面</SheetDescription>
          </SheetHeader>
          <Command className="min-h-0 flex-1 rounded-none!">
            <CommandInput placeholder="搜索页面..." />
            <CommandList className="max-h-none flex-1">
              <CommandEmpty>未找到匹配页面</CommandEmpty>
              <CommandGroup heading="工作台">
                <CommandItem onSelect={() => go('/')}>概览仪表盘</CommandItem>
                <CommandItem onSelect={() => go('/playground')}>聊天测试 (Playground)</CommandItem>
                <CommandItem onSelect={() => go('/models')}>模型广场</CommandItem>
                <CommandItem onSelect={() => go('/leaderboard')}>使用排行榜</CommandItem>
                <CommandItem onSelect={() => go('/tokens')}>API 令牌</CommandItem>
                <CommandItem onSelect={() => go('/logs')}>消费与插件日志</CommandItem>
                <CommandItem onSelect={() => go('/billing')}>钱包充值</CommandItem>
              </CommandGroup>
              {isAdmin && (
                <>
                  <CommandGroup heading="运营控制台">
                    <CommandItem onSelect={() => go('/admin/plugins')}>插件中心</CommandItem>
                    <CommandItem onSelect={() => go('/admin/accounts')}>上游账号池</CommandItem>
                    <CommandItem onSelect={() => go('/admin/routing')}>模型路由与降级</CommandItem>
                    <CommandItem onSelect={() => go('/admin/users')}>用户管理</CommandItem>
                    <CommandItem onSelect={() => go('/admin/groups')}>分组模型配置</CommandItem>
                    <CommandItem onSelect={() => go('/admin/system')}>系统设置</CommandItem>
                  </CommandGroup>
                  {pluginNavItems.length > 0 && (
                    <CommandGroup heading="插件工作区">
                      {pluginNavItems.map((it) => (
                        <CommandItem key={`${it.plugin_id}:${it.page_id}`} onSelect={() => go(it.path)}>
                          {it.label}
                        </CommandItem>
                      ))}
                    </CommandGroup>
                  )}
                  {groups.length > 0 && (
                    <CommandGroup heading="分组列表">
                      {groups.map((g) => (
                        <CommandItem key={g.id} onSelect={() => go(`/admin/groups/${g.id}`)}>
                          {g.name}
                        </CommandItem>
                      ))}
                    </CommandGroup>
                  )}
                </>
              )}
            </CommandList>
          </Command>
        </SheetContent>
      </Sheet>
    </header>
  )
}
