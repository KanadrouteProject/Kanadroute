import { useState } from 'react'
import { ActivityIcon, EyeIcon, EyeOffIcon } from 'lucide-react'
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
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { AuthStage } from '@/components/layout/AuthStage'
import { useAuth } from '@/context/auth'
import { apiFetch } from '@/lib/api'
import { useTransitionNavigate } from '@/lib/view-transition'
import type { UserDTO } from '@/types'

function evaluatePasswordStrength(pwd: string): { value: number; label: string } {
  if (!pwd) return { value: 0, label: '请输入至少 6 位密码' }
  let score = 0
  if (pwd.length >= 6) score += 25
  if (pwd.length >= 10) score += 25
  if (/[A-Z]/.test(pwd) && /[a-z]/.test(pwd)) score += 20
  if (/\d/.test(pwd)) score += 15
  if (/[^A-Za-z0-9]/.test(pwd)) score += 15
  const clamped = Math.min(100, score)
  if (clamped < 45) return { value: clamped, label: '强度偏弱，建议混合大小写与数字' }
  if (clamped < 75) return { value: clamped, label: '强度良好' }
  return { value: clamped, label: '强度很高' }
}

export function LoginPage() {
  const { bootstrap, setUser, refresh } = useAuth()
  const transitionNavigate = useTransitionNavigate()
  const [mode, setMode] = useState<'login' | 'register'>('login')
  const [username, setUsername] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [busy, setBusy] = useState(false)

  const siteName = bootstrap?.site_name || 'Kanadroute'
  const subtitle = bootstrap?.site_subtitle || '统一微内核 2OAPI 网关'
  const strength = evaluatePasswordStrength(password)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      const endpoint = mode === 'login' ? '/api/auth/login' : '/api/auth/register'
      const res = await apiFetch<{ user: UserDTO }>(endpoint, {
        method: 'POST',
        body: JSON.stringify(
          mode === 'login'
            ? { username, password }
            : { username, email: email || null, password },
        ),
      })
      setUser(res.user)
      await refresh()
      toast.success(mode === 'login' ? '登录成功' : '注册成功')
      transitionNavigate('/')
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '操作失败')
    } finally {
      setBusy(false)
    }
  }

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
            <CardTitle className="text-xl tracking-tight">
              {mode === 'login' ? '登录控制台' : '创建新账号'}
            </CardTitle>
            <CardDescription>
              {mode === 'login'
                ? '输入账号凭据以访问插件调度与配额控制台。'
                : '注册后即可申请 API 令牌并调用统一模型接口。'}
            </CardDescription>
          </div>
        </CardHeader>
        <form onSubmit={submit}>
          <CardContent className="flex flex-col gap-4">
            <Tabs
              value={mode}
              onValueChange={(v) => {
                setMode(v as 'login' | 'register')
                setShowPassword(false)
              }}
            >
              {bootstrap?.allow_registration && (
                <TabsList className="grid w-full grid-cols-2">
                  <TabsTrigger value="login">账号登录</TabsTrigger>
                  <TabsTrigger value="register">注册新用户</TabsTrigger>
                </TabsList>
              )}
              <TabsContent value="login" className="kr-tab-enter pt-2">
                <FieldGroup>
                  <Field>
                    <FieldLabel htmlFor="login-user">用户名</FieldLabel>
                    <Input
                      id="login-user"
                      name="username"
                      autoComplete="username"
                      spellCheck={false}
                      autoCapitalize="none"
                      autoCorrect="off"
                      enterKeyHint="next"
                      placeholder="输入用户名"
                      value={username}
                      onChange={(e) => setUsername(e.target.value)}
                      required
                    />
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="login-pwd">密码</FieldLabel>
                    <InputGroup>
                      <InputGroupInput
                        id="login-pwd"
                        name="password"
                        type={showPassword ? 'text' : 'password'}
                        autoComplete="current-password"
                        enterKeyHint="done"
                        placeholder="输入登录密码"
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        required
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
                  </Field>
                </FieldGroup>
              </TabsContent>
              <TabsContent value="register" className="kr-tab-enter pt-2">
                <FieldGroup>
                  <Field>
                    <FieldLabel htmlFor="reg-user">用户名</FieldLabel>
                    <Input
                      id="reg-user"
                      name="username"
                      autoComplete="username"
                      spellCheck={false}
                      autoCapitalize="none"
                      autoCorrect="off"
                      enterKeyHint="next"
                      placeholder="至少 2 个字符"
                      value={username}
                      onChange={(e) => setUsername(e.target.value)}
                      required
                      minLength={2}
                    />
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="reg-email">邮箱（可选）</FieldLabel>
                    <Input
                      id="reg-email"
                      name="email"
                      type="email"
                      autoComplete="email"
                      spellCheck={false}
                      enterKeyHint="next"
                      placeholder="name@example.com"
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                    />
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="reg-pwd">密码</FieldLabel>
                    <InputGroup>
                      <InputGroupInput
                        id="reg-pwd"
                        name="new-password"
                        type={showPassword ? 'text' : 'password'}
                        autoComplete="new-password"
                        enterKeyHint="done"
                        placeholder="至少 6 位字符"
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
              </TabsContent>
            </Tabs>
          </CardContent>
          <CardFooter className="pt-2">
            <Button type="submit" className="w-full" disabled={busy}>
              {busy && <Spinner data-icon="inline-start" />}
              {mode === 'login' ? '登录控制台' : '创建账号并登录'}
            </Button>
          </CardFooter>
        </form>
      </Card>
    </AuthStage>
  )
}
