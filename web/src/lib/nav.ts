import {
  BotIcon,
  CreditCardIcon,
  GitBranchIcon,
  KeyRoundIcon,
  LayoutDashboardIcon,
  PlugZapIcon,
  ScrollTextIcon,
  ServerIcon,
  SparklesIcon,
  TrophyIcon,
  UsersIcon,
  WalletIcon,
  type LucideIcon,
} from 'lucide-react'
import type { GroupDTO, PluginNavItemDTO } from '@/types'

export interface NavSubPageConfig {
  hash: string
  label: string
  adminOnly?: boolean
  aliases?: readonly string[]
  keywords?: readonly string[]
}

export interface NavItemConfig {
  to: string
  label: string
  shortLabel?: string
  icon: LucideIcon
  end?: boolean
  adminOnly?: boolean
  mobilePin?: boolean
  collapsible?: boolean
  keywords?: readonly string[]
  subPages?: readonly NavSubPageConfig[]
}

export interface NavGroupConfig {
  id: string
  label: string
  adminOnly?: boolean
  items: readonly NavItemConfig[]
}

export const MOBILE_NAV_CONFIG = {
  wideBreakpointPx: 420,
  maxVisibleWide: 4,
  maxVisibleCompact: 3,
} as const

export const NAV_GROUPS: readonly NavGroupConfig[] = [
  {
    id: 'workspace',
    label: '工作台',
    items: [
      {
        to: '/',
        label: '概览仪表盘',
        shortLabel: '概览',
        icon: LayoutDashboardIcon,
        end: true,
        mobilePin: true,
        keywords: ['dashboard', 'home', 'overview', '概览', '首页', '仪表盘'],
      },
      {
        to: '/playground',
        label: '聊天测试',
        shortLabel: '对话',
        icon: BotIcon,
        mobilePin: true,
        keywords: ['playground', 'chat', '聊天', '对话', '测试'],
      },
      {
        to: '/models',
        label: '模型广场',
        shortLabel: '模型',
        icon: SparklesIcon,
        mobilePin: true,
        keywords: ['models', 'square', '模型', '广场'],
      },
      {
        to: '/leaderboard',
        label: '使用排行榜',
        shortLabel: '排行',
        icon: TrophyIcon,
        keywords: ['leaderboard', 'rank', '排行', '榜单'],
      },
      {
        to: '/tokens',
        label: 'API 令牌',
        shortLabel: '令牌',
        icon: KeyRoundIcon,
        mobilePin: true,
        keywords: ['tokens', 'api key', '密钥', '令牌'],
      },
      {
        to: '/logs',
        label: '消费日志',
        shortLabel: '日志',
        icon: ScrollTextIcon,
        collapsible: true,
        keywords: ['logs', 'billing', 'audit', '日志', '消费', '插件日志'],
        subPages: [
          {
            hash: 'requests',
            label: '请求消费日志',
            keywords: ['request', 'usage', 'cost', '请求', '消费'],
          },
          {
            hash: 'plugins',
            label: '插件运行日志',
            adminOnly: true,
            keywords: ['plugin', 'worker', 'job', '插件', '任务'],
          },
        ],
      },
      {
        to: '/billing',
        label: '钱包充值',
        shortLabel: '钱包',
        icon: WalletIcon,
        keywords: ['billing', 'wallet', 'quota', '钱包', '充值', '余额'],
      },
    ],
  },
  {
    id: 'admin',
    label: '运营控制台',
    adminOnly: true,
    items: [
      {
        to: '/admin/plugins',
        label: '插件中心',
        shortLabel: '插件',
        icon: PlugZapIcon,
        adminOnly: true,
        keywords: ['plugins', 'install', 'hotload', '插件'],
      },
      {
        to: '/admin/accounts',
        label: '上游账号池',
        shortLabel: '账号',
        icon: CreditCardIcon,
        adminOnly: true,
        keywords: ['accounts', 'pool', 'oauth', '账号', '凭据'],
      },
      {
        to: '/admin/routing',
        label: '路由与降级',
        shortLabel: '路由',
        icon: GitBranchIcon,
        adminOnly: true,
        keywords: ['routing', 'fallback', 'priority', '路由', '降级'],
      },
      {
        to: '/admin/users',
        label: '用户管理',
        shortLabel: '用户',
        icon: UsersIcon,
        adminOnly: true,
        keywords: ['users', 'members', 'roles', '用户', '成员'],
      },
      {
        to: '/admin/system',
        label: '系统设置',
        shortLabel: '设置',
        icon: ServerIcon,
        adminOnly: true,
        collapsible: true,
        keywords: ['system', 'settings', 'config', '系统', '设置'],
        subPages: [
          {
            hash: 'general',
            label: '通用配置',
            keywords: ['general', 'site', 'registration', '通用', '站点'],
          },
          {
            hash: 'wallpaper',
            label: '登录壁纸',
            keywords: ['wallpaper', 'auth', 'blur', '壁纸', '模糊'],
          },
          {
            hash: 'alerts',
            label: '告警通知',
            keywords: ['alerts', 'webhook', 'notify', '告警', '通知'],
          },
          {
            hash: 'audit',
            label: '审计日志',
            keywords: ['audit', 'security', 'history', '审计', '操作'],
          },
        ],
      },
    ],
  },
]

export function getVisibleSubPages(
  item: NavItemConfig,
  isAdmin: boolean,
): readonly NavSubPageConfig[] {
  if (!item.subPages?.length) return []
  return item.subPages.filter((sub) => !sub.adminOnly || isAdmin)
}

export function isNavItemMatch(item: NavItemConfig, pathname: string): boolean {
  return item.end
    ? pathname === item.to
    : pathname === item.to || pathname.startsWith(`${item.to}/`)
}

export function resolveActiveSubPageHash(
  item: NavItemConfig,
  pathname: string,
  hash: string,
  isAdmin = true,
): string | null {
  const subs = getVisibleSubPages(item, isAdmin)
  if (!subs.length) return null
  if (!isNavItemMatch(item, pathname)) return null
  const normalized = hash.replace(/^#/, '').trim().toLowerCase()
  if (normalized) {
    const found = subs.find(
      (sub) =>
        sub.hash.toLowerCase() === normalized ||
        sub.aliases?.some((alias) => alias.toLowerCase() === normalized),
    )
    if (found) return found.hash
  }
  return subs[0].hash
}

export function resolveRouteTitle(
  pathname: string,
  groups: readonly GroupDTO[],
  pluginNavItems: readonly PluginNavItemDTO[],
): string {
  if (pathname.startsWith('/admin/groups/')) {
    const gid = pathname.slice('/admin/groups/'.length)
    const found = groups.find((g) => g.id === gid)
    return found ? `分组模型 · ${found.name}` : '分组模型配置'
  }
  if (pathname === '/admin/groups') {
    return '分组模型配置'
  }
  if (pathname.startsWith('/admin/p/')) {
    const found = pluginNavItems.find((it) => it.path === pathname)
    return found ? found.label : '插件工作台'
  }
  for (const group of NAV_GROUPS) {
    for (const item of group.items) {
      if (isNavItemMatch(item, pathname)) {
        return item.label
      }
    }
  }
  return '控制台'
}

export function resolveRouteSubTitle(
  pathname: string,
  hash: string,
  isAdmin: boolean,
): string | null {
  for (const group of NAV_GROUPS) {
    for (const item of group.items) {
      if (item.subPages?.length && isNavItemMatch(item, pathname)) {
        const subs = getVisibleSubPages(item, isAdmin)
        if (subs.length <= 1) return null
        const activeHash = resolveActiveSubPageHash(item, pathname, hash, isAdmin)
        const found = subs.find((sub) => sub.hash === activeHash)
        return found ? found.label : null
      }
    }
  }
  return null
}

export function getMobileDockItems(
  isAdmin: boolean,
  isWideMobile: boolean,
): NavItemConfig[] {
  const maxSlots = isWideMobile
    ? MOBILE_NAV_CONFIG.maxVisibleWide
    : MOBILE_NAV_CONFIG.maxVisibleCompact
  const allItems = NAV_GROUPS.filter((g) => !g.adminOnly || isAdmin).flatMap((g) =>
    g.items.filter((item) => !item.adminOnly || isAdmin),
  )
  const pinned = allItems.filter((item) => item.mobilePin)
  const unpinned = allItems.filter((item) => !item.mobilePin)
  return [...pinned, ...unpinned].slice(0, maxSlots)
}
