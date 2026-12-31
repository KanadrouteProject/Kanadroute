import { useEffect, useState } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import {
  ActivityIcon,
  ChevronRightIcon,
  LayersIcon,
  PlusIcon,
} from 'lucide-react'
import { toast } from 'sonner'
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from '@/components/ui/collapsible'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupAction,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSub,
  SidebarMenuSubButton,
  SidebarMenuSubItem,
  SidebarRail,
  SidebarSeparator,
  useSidebar,
} from '@/components/ui/sidebar'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet'
import { Button } from '@/components/ui/button'
import { Field, FieldDescription, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Switch } from '@/components/ui/switch'
import { Spinner } from '@/components/ui/spinner'
import { ChangePasswordSheet, SidebarUserMenu } from '@/components/layout/SidebarUserMenu'
import { PluginGlyph } from '@/components/plugins/PluginGlyph'
import { useAuth } from '@/context/auth'
import { useGroups } from '@/context/groups'
import { usePluginNav } from '@/context/plugin-nav'
import { apiFetch } from '@/lib/api'
import {
  getVisibleSubPages,
  isNavItemMatch,
  NAV_GROUPS,
  resolveActiveSubPageHash,
} from '@/lib/nav'
import { cn } from '@/lib/utils'
import { useTransitionNavigate } from '@/lib/view-transition'
import type { GroupDTO } from '@/types'

export function AppSidebar() {
  const { isMobile, state } = useSidebar()
  const location = useLocation()
  const { user, bootstrap } = useAuth()
  const { groups, loading: groupsLoading, refreshGroups } = useGroups()
  const { items: pluginNavItems } = usePluginNav()
  const transitionNavigate = useTransitionNavigate()
  const [passwordOpen, setPasswordOpen] = useState(false)
  const [createGroupOpen, setCreateGroupOpen] = useState(false)
  const [creatingGroup, setCreatingGroup] = useState(false)
  const [groupForm, setGroupForm] = useState({
    name: '',
    description: '',
    multiplier: '1.0',
    is_default: false,
    whitelistMode: false,
  })
  const isAdmin = user?.role === 'admin' || user?.role === 'root'

  const [openMenus, setOpenMenus] = useState<Record<string, boolean>>(() => {
    const initial: Record<string, boolean> = {}
    for (const group of NAV_GROUPS) {
      for (const item of group.items) {
        if (item.collapsible && item.subPages?.length && isNavItemMatch(item, location.pathname)) {
          initial[item.to] = true
        }
      }
    }
    return initial
  })

  useEffect(() => {
    setOpenMenus((prev) => {
      let changed = false
      const next = { ...prev }
      for (const group of NAV_GROUPS) {
        for (const item of group.items) {
          if (
            item.collapsible &&
            item.subPages?.length &&
            isNavItemMatch(item, location.pathname) &&
            !prev[item.to]
          ) {
            next[item.to] = true
            changed = true
          }
        }
      }
      return changed ? next : prev
    })
  }, [location.pathname])

  const handleNavClick = (
    e: React.MouseEvent<HTMLAnchorElement>,
    to: string,
  ) => {
    if (
      e.defaultPrevented ||
      e.button !== 0 ||
      e.metaKey ||
      e.ctrlKey ||
      e.shiftKey ||
      e.altKey
    ) {
      return
    }
    if (`${location.pathname}${location.search}${location.hash}` === to) {
      return
    }
    e.preventDefault()
    transitionNavigate(to)
  }

  const handleCreateGroup = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!groupForm.name.trim()) return
    setCreatingGroup(true)
    try {
      const created = await apiFetch<GroupDTO>('/api/admin/groups', {
        method: 'POST',
        body: JSON.stringify({
          name: groupForm.name.trim(),
          description: groupForm.description.trim(),
          multiplier: Math.max(0, Number(groupForm.multiplier || 1.0)),
          is_default: groupForm.is_default,
          allowed_models: groupForm.whitelistMode ? [] : null,
        }),
      })
      toast.success(`已创建分组「${created.name}」`)
      setCreateGroupOpen(false)
      setGroupForm({
        name: '',
        description: '',
        multiplier: '1.0',
        is_default: false,
        whitelistMode: false,
      })
      await refreshGroups()
      transitionNavigate(`/admin/groups/${created.id}`)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '创建分组失败')
    } finally {
      setCreatingGroup(false)
    }
  }

  if (isMobile) {
    return null
  }

  const siteName = bootstrap?.site_name || 'Kanadroute'

  return (
    <Sidebar collapsible="icon" variant="sidebar">
      <SidebarHeader>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton size="lg" asChild className="transition-colors duration-150">
              <NavLink to="/" onClick={(e) => handleNavClick(e, '/')}>
                <div className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground">
                  <ActivityIcon />
                </div>
                <span className="truncate text-sm font-semibold transition-[opacity,transform] duration-200 ease-out motion-reduce:transition-none group-data-[collapsible=icon]:pointer-events-none group-data-[collapsible=icon]:-translate-x-1.5 group-data-[collapsible=icon]:opacity-0">
                  {siteName}
                </span>
              </NavLink>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>

      <SidebarContent>
        {NAV_GROUPS.filter((group) => !group.adminOnly || isAdmin).map((group) => (
          <SidebarGroup key={group.id}>
            <SidebarGroupLabel>{group.label}</SidebarGroupLabel>
            <SidebarGroupContent>
              <SidebarMenu>
                {group.items
                  .filter((item) => !item.adminOnly || isAdmin)
                  .map((item) => {
                    const active = isNavItemMatch(item, location.pathname)
                    const visibleSubs = getVisibleSubPages(item, isAdmin)

                    if (item.collapsible && visibleSubs.length > 1) {
                      const activeSubHash = resolveActiveSubPageHash(
                        item,
                        location.pathname,
                        location.hash,
                        isAdmin,
                      )
                      const isOpen = Boolean(openMenus[item.to])

                      if (state === 'collapsed') {
                        return (
                          <SidebarMenuItem key={item.to}>
                            <DropdownMenu>
                              <DropdownMenuTrigger asChild>
                                <SidebarMenuButton
                                  isActive={active}
                                  className="transition-colors duration-150"
                                  aria-label={item.label}
                                >
                                  <item.icon />
                                  <span className="truncate">{item.label}</span>
                                </SidebarMenuButton>
                              </DropdownMenuTrigger>
                              <DropdownMenuContent
                                side="right"
                                align="start"
                                sideOffset={8}
                                className="min-w-44"
                              >
                                <DropdownMenuLabel>{item.label}</DropdownMenuLabel>
                                <DropdownMenuSeparator />
                                <DropdownMenuGroup>
                                  {visibleSubs.map((sub) => {
                                    const subTarget = `${item.to}#${sub.hash}`
                                    const isSubActive = activeSubHash === sub.hash
                                    return (
                                      <DropdownMenuItem
                                        key={subTarget}
                                        className={cn(
                                          isSubActive &&
                                            'bg-surface-selected font-medium text-surface-selected-foreground',
                                        )}
                                        onSelect={() => transitionNavigate(subTarget)}
                                      >
                                        <span className="truncate">{sub.label}</span>
                                      </DropdownMenuItem>
                                    )
                                  })}
                                </DropdownMenuGroup>
                              </DropdownMenuContent>
                            </DropdownMenu>
                          </SidebarMenuItem>
                        )
                      }

                      return (
                        <Collapsible
                          key={item.to}
                          asChild
                          open={isOpen}
                          onOpenChange={(nextOpen) =>
                            setOpenMenus((prev) => ({ ...prev, [item.to]: nextOpen }))
                          }
                          className="group/collapsible"
                        >
                          <SidebarMenuItem>
                            <CollapsibleTrigger asChild>
                              <SidebarMenuButton
                                isActive={active && !isOpen}
                                tooltip={item.label}
                                className={cn(
                                  'transition-colors duration-150',
                                  active &&
                                    isOpen &&
                                    'font-medium text-sidebar-accent-foreground',
                                )}
                              >
                                <item.icon />
                                <span className="truncate transition-[opacity,transform] duration-200 ease-out motion-reduce:transition-none group-data-[collapsible=icon]:-translate-x-1.5 group-data-[collapsible=icon]:opacity-0">
                                  {item.label}
                                </span>
                                <ChevronRightIcon className="ml-auto size-4 shrink-0 transition-transform duration-200 group-data-[state=open]/collapsible:rotate-90 group-data-[collapsible=icon]:hidden" />
                              </SidebarMenuButton>
                            </CollapsibleTrigger>
                            <CollapsibleContent className="app-collapsible-content">
                              <SidebarMenuSub>
                                {visibleSubs.map((sub) => {
                                  const subTarget = `${item.to}#${sub.hash}`
                                  const isSubActive = activeSubHash === sub.hash
                                  return (
                                    <SidebarMenuSubItem key={subTarget}>
                                      <SidebarMenuSubButton asChild isActive={isSubActive}>
                                        <NavLink
                                          to={subTarget}
                                          onClick={(e) => handleNavClick(e, subTarget)}
                                        >
                                          <span>{sub.label}</span>
                                        </NavLink>
                                      </SidebarMenuSubButton>
                                    </SidebarMenuSubItem>
                                  )
                                })}
                              </SidebarMenuSub>
                            </CollapsibleContent>
                          </SidebarMenuItem>
                        </Collapsible>
                      )
                    }

                    return (
                      <SidebarMenuItem key={item.to}>
                        <SidebarMenuButton
                          asChild
                          isActive={active}
                          tooltip={item.label}
                          className="transition-colors duration-150"
                        >
                          <NavLink
                            to={item.to}
                            end={item.end}
                            onClick={(e) => handleNavClick(e, item.to)}
                          >
                            <item.icon />
                            <span className="transition-[opacity,transform] duration-200 ease-out motion-reduce:transition-none group-data-[collapsible=icon]:-translate-x-1.5 group-data-[collapsible=icon]:opacity-0">
                              {item.label}
                            </span>
                          </NavLink>
                        </SidebarMenuButton>
                      </SidebarMenuItem>
                    )
                  })}
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        ))}

        {isAdmin && pluginNavItems.length > 0 && (
          <SidebarGroup>
            <SidebarGroupLabel>插件工作区</SidebarGroupLabel>
            <SidebarGroupContent>
              <SidebarMenu>
                {pluginNavItems.map((item) => {
                  const active = location.pathname === item.path
                  const tip = `${item.label}（${item.account_count} 个账号${item.reauth_count > 0 ? ` · ${item.reauth_count} 需重登` : ''}）`
                  return (
                    <SidebarMenuItem key={`${item.plugin_id}:${item.page_id}`}>
                      <SidebarMenuButton
                        asChild
                        isActive={active}
                        tooltip={tip}
                        className="transition-colors duration-150"
                      >
                        <NavLink to={item.path} onClick={(e) => handleNavClick(e, item.path)}>
                          <PluginGlyph iconUrl={item.icon_url} icon={item.icon} alt="" />
                          <span className="transition-[opacity,transform] duration-200 ease-out motion-reduce:transition-none group-data-[collapsible=icon]:-translate-x-1.5 group-data-[collapsible=icon]:opacity-0">
                            {item.label}
                          </span>
                        </NavLink>
                      </SidebarMenuButton>
                      <SidebarMenuBadge className="tabular-nums text-muted-foreground">
                        {item.account_count}
                      </SidebarMenuBadge>
                    </SidebarMenuItem>
                  )
                })}
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        )}

        {isAdmin && (
          <SidebarGroup>
            <SidebarGroupLabel>分组列表</SidebarGroupLabel>
            <SidebarGroupAction
              title="新建分组"
              aria-label="新建分组"
              onClick={() => setCreateGroupOpen(true)}
            >
              <PlusIcon />
            </SidebarGroupAction>
            <SidebarGroupContent>
              <SidebarMenu>
                {groups.map((g) => {
                  const to = `/admin/groups/${g.id}`
                  const active = location.pathname === to
                  const badgeText =
                    g.allowed_models === null ? '全部' : String(g.allowed_models.length)
                  const tip = `${g.name}（${g.allowed_models === null ? '全部模型' : `${g.allowed_models.length} 个模型`} · ×${g.multiplier}）`
                  return (
                    <SidebarMenuItem key={g.id}>
                      <SidebarMenuButton
                        asChild
                        isActive={active}
                        tooltip={tip}
                        className="transition-colors duration-150"
                      >
                        <NavLink to={to} onClick={(e) => handleNavClick(e, to)}>
                          <LayersIcon />
                          <span className="transition-[opacity,transform] duration-200 ease-out motion-reduce:transition-none group-data-[collapsible=icon]:-translate-x-1.5 group-data-[collapsible=icon]:opacity-0">
                            {g.name}
                          </span>
                        </NavLink>
                      </SidebarMenuButton>
                      <SidebarMenuBadge className="tabular-nums text-muted-foreground">
                        {badgeText}
                      </SidebarMenuBadge>
                    </SidebarMenuItem>
                  )
                })}
                {groups.length === 0 && !groupsLoading && (
                  <SidebarMenuItem>
                    <SidebarMenuButton asChild tooltip="管理分组">
                      <NavLink to="/admin/groups" onClick={(e) => handleNavClick(e, '/admin/groups')}>
                        <LayersIcon />
                        <span className="text-muted-foreground transition-[opacity,transform] duration-200 ease-out motion-reduce:transition-none group-data-[collapsible=icon]:-translate-x-1.5 group-data-[collapsible=icon]:opacity-0">
                          暂无分组，点击 + 新建
                        </span>
                      </NavLink>
                    </SidebarMenuButton>
                  </SidebarMenuItem>
                )}
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        )}
      </SidebarContent>

      <SidebarSeparator className="mx-0 transition-opacity duration-200" />
      <SidebarFooter>
        <SidebarUserMenu onChangePassword={() => setPasswordOpen(true)} />
      </SidebarFooter>
      <SidebarRail />

      <ChangePasswordSheet open={passwordOpen} onOpenChange={setPasswordOpen} />

      {isAdmin && (
        <Sheet open={createGroupOpen} onOpenChange={setCreateGroupOpen}>
          <SheetContent size="md" className="flex flex-col">
            <SheetHeader>
              <SheetTitle>新建用户分组</SheetTitle>
              <SheetDescription>创建后将自动跳转至该分组页面，方便为其添加热载入模型。</SheetDescription>
            </SheetHeader>
            <form onSubmit={handleCreateGroup} className="flex min-h-0 flex-1 flex-col">
              <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
                <FieldGroup>
                  <Field>
                    <FieldLabel htmlFor="sb-grp-name">分组名称</FieldLabel>
                    <Input
                      id="sb-grp-name"
                      value={groupForm.name}
                      onChange={(e) => setGroupForm((p) => ({ ...p, name: e.target.value }))}
                      placeholder="例如：dev-team 或 enterprise"
                      required
                    />
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="sb-grp-desc">分组说明</FieldLabel>
                    <Input
                      id="sb-grp-desc"
                      value={groupForm.description}
                      onChange={(e) => setGroupForm((p) => ({ ...p, description: e.target.value }))}
                      placeholder="用途与访问范围说明"
                    />
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="sb-grp-mult">计费倍率</FieldLabel>
                    <Input
                      id="sb-grp-mult"
                      type="number"
                      step="0.05"
                      min="0"
                      max="100"
                      value={groupForm.multiplier}
                      onChange={(e) => setGroupForm((p) => ({ ...p, multiplier: e.target.value }))}
                    />
                    <FieldDescription>0 表示免费分组，0.8 表示八折，1.0 表示原价计费。</FieldDescription>
                  </Field>
                  <Field orientation="horizontal" className="items-center justify-between rounded-lg border p-3">
                    <div>
                      <FieldLabel htmlFor="sb-grp-wl">启用模型白名单模式</FieldLabel>
                      <FieldDescription>开启后仅允许访问手动添加至该分组的模型。</FieldDescription>
                    </div>
                    <Switch
                      id="sb-grp-wl"
                      checked={groupForm.whitelistMode}
                      onCheckedChange={(v) => setGroupForm((p) => ({ ...p, whitelistMode: v }))}
                    />
                  </Field>
                  <Field orientation="horizontal" className="items-center justify-between rounded-lg border p-3">
                    <div>
                      <FieldLabel htmlFor="sb-grp-def">设为默认分组</FieldLabel>
                      <FieldDescription>新用户未指定分组时将自动加入默认分组。</FieldDescription>
                    </div>
                    <Switch
                      id="sb-grp-def"
                      checked={groupForm.is_default}
                      onCheckedChange={(v) => setGroupForm((p) => ({ ...p, is_default: v }))}
                    />
                  </Field>
                </FieldGroup>
              </div>
              <SheetFooter className="flex-row justify-end gap-2 border-t pt-3">
                <Button type="button" variant="outline" onClick={() => setCreateGroupOpen(false)}>
                  取消
                </Button>
                <Button type="submit" disabled={creatingGroup}>
                  {creatingGroup && <Spinner data-icon="inline-start" />}
                  创建并配置模型
                </Button>
              </SheetFooter>
            </form>
          </SheetContent>
        </Sheet>
      )}
    </Sidebar>
  )
}
