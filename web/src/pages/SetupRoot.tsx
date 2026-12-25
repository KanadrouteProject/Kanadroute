import { useState } from 'react'
import { ActivityIcon, EyeIcon, EyeOffIcon, ShieldCheckIcon } from 'lucide-react'
import { toast } from 'sonner'
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { Field, FieldDescription, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from '@/components/ui/input-group'
import { Progress } from '@/components/ui/progress'
import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/spinner'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { AuthStage } from '@/components/layout/AuthStage'
import { useAuth } from '@/context/auth'
import { apiFetch } from '@/lib/api'
import { useTransitionNavigate } from '@/lib/view-transition'
import type { UserDTO } from '@/types'

function evaluatePasswordStrength(pwd: string): { value: number; label: string } {
  if (!pwd) return { value: 0, label: '请使用至少 6 位高强度密码。' }
  let score = 0
  if (pwd.length >= 6) score += 25
  if (pwd.length >= 10) score += 25
  if (/[A-Z]/.test(pwd) && /[a-z]/.test(pwd)) score += 20
  if (/\d/.test(pwd)) score += 15
  if (/[^A-Za-z0-9]/.test(pwd)) score += 15
  const clamped = Math.min(100, score)
  if (clamped < 45) return { value: clamped, label: '强度偏弱，建议混合大小写、数字与符号。' }
  if (clamped < 75) return { value: clamped, label: '强度良好，可满足日常管理需求。' }
  return { value: clamped, label: '强度很高。' }
}

export function SetupRootPage() {
  const { bootstrap, refresh, setUser } = useAuth()
  const transitionNavigate = useTransitionNavigate()
  const [username, setUsername] = useState('admin')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [busy, setBusy] = useState(false)

  const strength = evaluatePasswordStrength(password)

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

  const siteName = bootstrap?.site_name || 'Kanadroute'
  const subtitle = bootstrap?.site_subtitle || '统一微内核 2OAPI 网关'

  return (
    <AuthStage wallpapers={bootstrap?.auth_wallpapers}>
      <Card className="overflow-hidden border-border/70 bg-card/88 shadow-2xl backdrop-blur-xl">
        <div className="kr-accent-bar h-0.5 w-full" aria-hidden="true" />
        <CardHeader className="flex flex-col gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground shadow-sm">
              <ActivityIcon />
            </div>
            <div className="flex min-w-0 flex-col">
              <span className="truncate text-base leading-tight font-semibold tracking-tight">
                {siteName}
              </span>
              <span className="truncate text-xs text-muted-foreground">{subtitle}</span>
            </div>
          </div>
          <div className="flex flex-col gap-1">
            <CardTitle className="text-xl tracking-tight">初始化 {siteName}</CardTitle>
            <CardDescription>创建首个 Root 超级管理员账号</CardDescription>
          </div>
        </CardHeader>
        <form onSubmit={submit}>
          <CardContent className="flex flex-col gap-4">
            <Alert>
              <ShieldCheckIcon />
              <AlertTitle>首次启动引导</AlertTitle>
              <AlertDescription>
                Root 账号拥有插件热装/卸载、全局路由降级与用户角色管理的最高权限。
              </AlertDescription>
            </Alert>
            <FieldGroup>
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
                />
              </Field>
              <Field>
                <FieldLabel htmlFor="root-password">登录密码</FieldLabel>
                <InputGroup>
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
                  />
                  <InputGroupAddon align="inline-end">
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
          </CardContent>
          <CardFooter className="pt-2">
            <Button type="submit" className="w-full" disabled={busy}>
              {busy && <Spinner data-icon="inline-start" />}
              创建 Root 账号并进入控制台
            </Button>
          </CardFooter>
        </form>
      </Card>
    </AuthStage>
  )
}
