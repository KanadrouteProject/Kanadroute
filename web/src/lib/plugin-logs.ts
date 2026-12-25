export const PLUGIN_ACTION_LABELS: Record<string, string> = {
  'lifecycle.load': '插件加载',
  'lifecycle.enable': '启用插件',
  'lifecycle.disable': '停用插件',
  'lifecycle.reload': '热重载',
  'lifecycle.upload': '上传安装',
  'lifecycle.rollback': '版本回滚',
  'lifecycle.uninstall': '卸载插件',
  'config.update': '配置更新',
  'job.run': '定时任务',
  'action.execute': '账号动作',
  'action.batch': '批量任务',
  'auth.complete': '授权导入',
  'account.reauth_required': '需重登',
  'alert.emit': '触发告警',
}

export const PLUGIN_ACTION_OPTIONS = [
  { value: 'all', label: '全部行为' },
  ...Object.entries(PLUGIN_ACTION_LABELS).map(([value, label]) => ({
    value,
    label,
    keywords: [value],
  })),
]

export const PLUGIN_LEVEL_OPTIONS = [
  { value: 'all', label: '全部级别' },
  { value: 'info', label: '信息 (Info)' },
  { value: 'warning', label: '警告 (Warning)' },
  { value: 'error', label: '错误 (Error)' },
]

export function pluginActionLabel(action: string): string {
  return PLUGIN_ACTION_LABELS[action] || action
}

export function pluginLevelBadge(level: string): {
  label: string
  variant: 'secondary' | 'outline' | 'destructive'
} {
  if (level === 'error') return { label: '错误', variant: 'destructive' }
  if (level === 'warning') return { label: '警告', variant: 'outline' }
  return { label: '信息', variant: 'secondary' }
}
