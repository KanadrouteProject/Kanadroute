import { useState } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import {
  ActivityIcon,
  BotIcon,
  CreditCardIcon,
  GitBranchIcon,
  ImageIcon,
  KeyRoundIcon,
  LayersIcon,
  LayoutDashboardIcon,
  PlugZapIcon,
  PlusIcon,
  ScrollTextIcon,
  ServerIcon,
  SparklesIcon,
  UsersIcon,
  WalletIcon,
} from 'lucide-react'
import { toast } from 'sonner'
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
  SidebarRail,
  SidebarSeparator,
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
import { SidebarUserMenu } from '@/components/layout/SidebarUserMenu'
import { WallpaperSettingsSheet } from '@/components/layout/WallpaperSettingsSheet'
import { PluginGlyph } from '@/components/plugins/PluginGlyph'
import { useAuth } from '@/context/auth'
import { useGroups } from '@/context/groups'
import { usePluginNav } from '@/context/plugin-nav'
import { apiFetch } from '@/lib/api'
import { useTransitionNavigate } from '@/lib/view-transition'
import type { GroupDTO } from '@/types'

const WORKSPACE_ITEMS = [
  { to: '/', label: '概览仪表盘', icon: LayoutDashboardIcon, end: true },
  { to: '/playground', label: '聊天测试', icon: BotIcon },
  { to: '/models', label: '模型广场', icon: SparklesIcon },
  { to: '/tokens', label: 'API 令牌', icon: KeyRoundIcon },
  { to: '/logs', label: '消费日志', icon: ScrollTextIcon },
  { to: '/billing', label: '钱包充值', icon: WalletIcon },
] as const

const ADMIN_ITEMS = [
  { to: '/admin/plugins', label: '插件中心', icon: PlugZapIcon },
  { to: '/admin/accounts', label: '上游账号池', icon: CreditCardIcon },
  { to: '/admin/routing', label: '路由与降级', icon: GitBranchIcon },
  { to: '/admin/users', label: '用户管理', icon: UsersIcon },
  { to: '/admin/system', label: '系统设置', icon: ServerIcon },
] as const

export function AppSidebar() {
  const location = useLocation()
  const { user, bootstrap } = useAuth()
  const { groups, loading: groupsLoading, refreshGroups } = useGroups()
  const { items: pluginNavItems } = usePluginNav()
  const transitionNavigate = useTransitionNavigate()
  const [wpOpen, setWpOpen] = useState(false)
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
    if (location.pathname === to) {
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
                <div className="grid flex-1 text-left text-sm leading-tight transition-[opacity,transform] duration-200 ease-out motion-reduce:transition-none group-data-[collapsible=icon]:pointer-events-none group-data-[collapsible=icon]:-translate-x-1.5 group-data-[collapsible=icon]:opacity-0">
                  <span className="truncate font-semibold">{bootstrap?.site_name || 'Kanadroute'}</span>
                  <span className="truncate text-xs text-muted-foreground">统一微内核 2OAPI 网关</span>
                </div>
              </NavLink>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>
      <SidebarContent>
        <SidebarGroup>
          <SidebarGroupLabel>工作台</SidebarGroupLabel>
          <SidebarGroupContent>
            <SidebarMenu>
              {WORKSPACE_ITEMS.map((item) => {
                const end = 'end' in item && item.end
                const active = end
                  ? location.pathname === item.to
                  : location.pathname === item.to || location.pathname.startsWith(`${item.to}/`)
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
                        end={end}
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

        {isAdmin && (
          <>
            <SidebarGroup>
              <SidebarGroupLabel>运营控制台</SidebarGroupLabel>
              <SidebarGroupContent>
                <SidebarMenu>
                  {ADMIN_ITEMS.map((item) => {
                    const active =
                      location.pathname === item.to || location.pathname.startsWith(`${item.to}/`)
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
                  <SidebarMenuItem>
                    <SidebarMenuButton
                      tooltip="登录壁纸"
                      onClick={() => setWpOpen(true)}
                      className="transition-colors duration-150"
                    >
                      <ImageIcon />
                      <span className="transition-[opacity,transform] duration-200 ease-out motion-reduce:transition-none group-data-[collapsible=icon]:-translate-x-1.5 group-data-[collapsible=icon]:opacity-0">
                        登录壁纸
                      </span>
                    </SidebarMenuButton>
                  </SidebarMenuItem>
                </SidebarMenu>
              </SidebarGroupContent>
            </SidebarGroup>

            {pluginNavItems.length > 0 && (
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
                              <PluginGlyph
                                iconUrl={item.icon_url}
                                icon={item.icon}
                                alt=""
                              />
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
          </>
        )}
      </SidebarContent>
      <SidebarSeparator className="mx-0 transition-opacity duration-200" />
      <SidebarFooter>
        <SidebarUserMenu />
      </SidebarFooter>
      <SidebarRail />
      {isAdmin && (
        <>
          <WallpaperSettingsSheet open={wpOpen} onOpenChange={setWpOpen} />
          <Sheet open={createGroupOpen} onOpenChange={setCreateGroupOpen}>
            <SheetContent className="flex flex-col">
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
                        <FieldLabel>启用模型白名单模式</FieldLabel>
                        <FieldDescription>开启后仅允许访问手动添加至该分组的模型。</FieldDescription>
                      </div>
                      <Switch
                        checked={groupForm.whitelistMode}
                        onCheckedChange={(v) => setGroupForm((p) => ({ ...p, whitelistMode: v }))}
                      />
                    </Field>
                    <Field orientation="horizontal" className="items-center justify-between rounded-lg border p-3">
                      <div>
                        <FieldLabel>设为默认分组</FieldLabel>
                        <FieldDescription>新用户未指定分组时将自动加入默认分组。</FieldDescription>
                      </div>
                      <Switch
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
        </>
      )}
    </Sidebar>
  )
}
