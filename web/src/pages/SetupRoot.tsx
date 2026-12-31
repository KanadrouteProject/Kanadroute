import { useState } from 'react'
import { EyeIcon, EyeOffIcon, ShieldCheckIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Field, FieldDescription, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from '@/components/ui/input-group'
import { Progress } from '@/components/ui/progress'
import { Spinner } from '@/components/ui/spinner'
import { AuthStage } from '@/components/layout/AuthStage'
import { useAuth } from '@/context/auth'
import { apiFetch } from '@/lib/api'
import { evaluatePasswordStrength } from '@/lib/password'
import { useTransitionNavigate } from '@/lib/view-transition'
import type { UserDTO } from '@/types'

export function SetupRootPage() {
  const { bootstrap, refresh, setUser } = useAuth()
  const transitionNavigate = useTransitionNavigate()
  const [username, setUsername] = useState('admin')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [busy, setBusy] = useState(false)

  const siteName = bootstrap?.site_name || 'Kanadroute'
  const strength = evaluatePasswordStrength(password, '请使用至少 6 位高强度密码。')

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      const res = await apiFetch<{ user: UserDTO }>('/api/auth/setup-root', {
        method: 'POST',
        body: JSON.stringify({ username, email: email || null, password }),
      })
      setUser(res.user)
      await refresh()
      toast.success('Root 管理员初始化完成')
      transitionNavigate('/')
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '初始化失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthStage wallpapers={bootstrap?.auth_wallpapers} siteName={siteName}>
      <div className="flex flex-col gap-6">
        <div className="flex flex-col items-center text-center">
          <h1 className="text-2xl font-semibold tracking-tight">初始化 {siteName}</h1>
        </div>

        <Alert variant="info">
          <ShieldCheckIcon />
          <AlertTitle>首次启动引导</AlertTitle>
          <AlertDescription>
            Root 账号拥有插件热装/卸载、全局路由降级与用户角色管理的最高权限。
          </AlertDescription>
        </Alert>

        <form onSubmit={submit} className="flex flex-col gap-6">
          <FieldGroup className="gap-4">
            <Field>
              <FieldLabel htmlFor="root-username">管理员用户名</FieldLabel>
              <Input
                id="root-username"
                name="username"
                autoComplete="username"
                spellCheck={false}
                autoCapitalize="none"
                autoCorrect="off"
                enterKeyHint="next"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                required
                minLength={2}
                className="h-11 rounded-full px-4 text-base md:h-9 md:rounded-lg md:px-3 md:text-sm"
              />
            </Field>
            <Field>
              <FieldLabel htmlFor="root-email">邮箱（可选）</FieldLabel>
              <Input
                id="root-email"
                name="email"
                type="email"
                autoComplete="email"
                spellCheck={false}
                enterKeyHint="next"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="admin@example.com"
                className="h-11 rounded-full px-4 text-base md:h-9 md:rounded-lg md:px-3 md:text-sm"
              />
            </Field>
            <Field>
              <FieldLabel htmlFor="root-password">登录密码</FieldLabel>
              <InputGroup className="h-11 rounded-full md:h-9 md:rounded-lg">
                <InputGroupInput
                  id="root-password"
                  name="new-password"
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="new-password"
                  enterKeyHint="done"
                  placeholder="至少 6 位高强度密码"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                  minLength={6}
                  className="h-full px-4 text-base md:px-3 md:text-sm"
                />
                <InputGroupAddon align="inline-end" className="pr-1.5">
                  <InputGroupButton
                    aria-label={showPassword ? '隐藏密码' : '显示密码'}
                    onClick={() => setShowPassword((prev) => !prev)}
                  >
                    {showPassword ? <EyeOffIcon /> : <EyeIcon />}
                  </InputGroupButton>
                </InputGroupAddon>
              </InputGroup>
              <div className="flex flex-col gap-1.5 pt-1">
                <Progress value={strength.value} className="h-1.5" />
                <FieldDescription>{strength.label}</FieldDescription>
              </div>
            </Field>
          </FieldGroup>

          <Button
            type="submit"
            disabled={busy}
            className="h-11 w-full rounded-full text-sm font-medium md:h-9 md:rounded-lg"
          >
            {busy && <Spinner data-icon="inline-start" />}
            创建 Root 账号并进入控制台
          </Button>
        </form>
      </div>
    </AuthStage>
  )
}
