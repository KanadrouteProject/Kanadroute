import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { useInstances } from '@/context/instances'
import { LOCAL_INSTANCE_ID } from '@/lib/instance'

export function InstanceContextBanner() {
  const { activeId, activeName, activeRemote, switchInstance } = useInstances()
  if (activeId === LOCAL_INSTANCE_ID) return null

  const statusText =
    activeRemote?.status === 'offline'
      ? '远程实例当前离线，账号池与分组操作可能失败。'
      : activeRemote?.status === 'auth_failed'
        ? '远程实例拒绝了已保存的 API 密钥，请在系统设置中更新。'
        : '账号池、分组与插件工作区由本机后端代理到该实例，浏览器不会跳转到远程地址。'

  return (
    <Alert className="mb-4">
      <AlertTitle>正在管理远程实例「{activeName}」</AlertTitle>
      <AlertDescription className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <span>{statusText}</span>
        <Button variant="outline" size="sm" onClick={() => switchInstance(LOCAL_INSTANCE_ID)}>
          返回本机
        </Button>
      </AlertDescription>
    </Alert>
  )
}
