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
import { useAuth } from '@/context/auth'
import { useGroups } from '@/context/groups'
import { usePluginNav } from '@/context/plugin-nav'
import {
  getVisibleSubPages,
  NAV_GROUPS,
  resolveRouteSubTitle,
  resolveRouteTitle,
} from '@/lib/nav'
import { useTransitionNavigate } from '@/lib/view-transition'

export function TopBar() {
  const { user, bootstrap } = useAuth()
  const { groups } = useGroups()
  const { items: pluginNavItems } = usePluginNav()
  const location = useLocation()
  const transitionNavigate = useTransitionNavigate()
  const [cmdOpen, setCmdOpen] = useState(false)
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

  const siteName = bootstrap?.site_name || 'Kanadroute'
  const title = resolveRouteTitle(location.pathname, groups, pluginNavItems)
  const subTitle = resolveRouteSubTitle(location.pathname, location.hash, isAdmin)

  const go = (path: string) => {
    setCmdOpen(false)
    transitionNavigate(path)
  }

  return (
    <header className="sticky top-0 z-20 flex h-14 shrink-0 items-center justify-between gap-4 border-b bg-background/95 px-4 backdrop-blur transition-colors duration-200">
      <div className="flex min-w-0 items-center gap-2">
        <SidebarTrigger className="hidden md:inline-flex" />
        <Separator orientation="vertical" className="hidden h-5 md:block" />
        <Breadcrumb className="min-w-0">
          <BreadcrumbList className="flex-nowrap">
            <BreadcrumbItem className="hidden min-w-0 sm:inline-flex">
              <span className="truncate text-muted-foreground">{siteName}</span>
            </BreadcrumbItem>
            <BreadcrumbSeparator className="hidden shrink-0 sm:block" />
            <BreadcrumbItem className="min-w-0">
              {subTitle ? (
                <span className="truncate text-muted-foreground">{title}</span>
              ) : (
                <BreadcrumbPage className="truncate">{title}</BreadcrumbPage>
              )}
            </BreadcrumbItem>
            {subTitle && (
              <>
                <BreadcrumbSeparator className="shrink-0" />
                <BreadcrumbItem className="min-w-0">
                  <BreadcrumbPage className="truncate">{subTitle}</BreadcrumbPage>
                </BreadcrumbItem>
              </>
            )}
          </BreadcrumbList>
        </Breadcrumb>
      </div>

      <div className="flex shrink-0 items-center gap-1.5">
        <Button
          variant="ghost"
          size="icon"
          aria-label="快速跳转"
          onClick={() => setCmdOpen(true)}
          className="sm:hidden"
        >
          <SearchIcon />
        </Button>
        <Button
          variant="outline"
          size="sm"
          onClick={() => setCmdOpen(true)}
          className="hidden gap-2 sm:flex"
        >
          <SearchIcon data-icon="inline-start" />
          <span className="text-muted-foreground">快速跳转</span>
          <Badge variant="secondary" className="font-mono text-xs">
            ⌘K
          </Badge>
        </Button>
        <ThemeToggle />
      </div>

      <Sheet open={cmdOpen} onOpenChange={setCmdOpen}>
        <SheetContent size="md" className="flex flex-col p-0">
          <SheetHeader className="border-b px-4 py-3">
            <SheetTitle>快速跳转</SheetTitle>
            <SheetDescription>搜索工作台、设置分页、插件工作区与分组</SheetDescription>
          </SheetHeader>
          <Command className="min-h-0 flex-1 rounded-none!">
            <CommandInput placeholder="搜索页面或功能..." />
            <CommandList className="max-h-none flex-1">
              <CommandEmpty>未找到匹配页面</CommandEmpty>
              {NAV_GROUPS.filter((group) => !group.adminOnly || isAdmin).map((group) => (
                <CommandGroup key={group.id} heading={group.label}>
                  {group.items
                    .filter((item) => !item.adminOnly || isAdmin)
                    .flatMap((item) => {
                      const entries = [
                        <CommandItem
                          key={item.to}
                          value={[item.label, ...(item.keywords ?? [])].join(' ')}
                          onSelect={() => go(item.to)}
                        >
                          <item.icon />
                          <span>{item.label}</span>
                        </CommandItem>,
                      ]
                      const subs = getVisibleSubPages(item, isAdmin)
                      if (subs.length > 1) {
                        for (const sub of subs) {
                          const target = `${item.to}#${sub.hash}`
                          entries.push(
                            <CommandItem
                              key={target}
                              value={[
                                item.label,
                                sub.label,
                                sub.hash,
                                ...(sub.aliases ?? []),
                                ...(sub.keywords ?? []),
                              ].join(' ')}
                              onSelect={() => go(target)}
                            >
                              <item.icon />
                              <span>{`${item.label} · ${sub.label}`}</span>
                            </CommandItem>,
                          )
                        }
                      }
                      return entries
                    })}
                </CommandGroup>
              ))}
              {isAdmin && pluginNavItems.length > 0 && (
                <CommandGroup heading="插件工作区">
                  {pluginNavItems.map((it) => (
                    <CommandItem
                      key={`${it.plugin_id}:${it.page_id}`}
                      value={`${it.label} ${it.plugin_id}`}
                      onSelect={() => go(it.path)}
                    >
                      {it.label}
                    </CommandItem>
                  ))}
                </CommandGroup>
              )}
              {isAdmin && groups.length > 0 && (
                <CommandGroup heading="分组列表">
                  {groups.map((g) => (
                    <CommandItem
                      key={g.id}
                      value={`${g.name} ${g.description ?? ''}`}
                      onSelect={() => go(`/admin/groups/${g.id}`)}
                    >
                      {g.name}
                    </CommandItem>
                  ))}
                </CommandGroup>
              )}
            </CommandList>
          </Command>
        </SheetContent>
      </Sheet>
    </header>
  )
}
