import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from 'react'
import { Link, Navigate, useLocation } from 'react-router-dom'
import { EyeIcon, EyeOffIcon } from 'lucide-react'
import { toast } from 'sonner'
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
import { SmoothHeightBox } from '@/components/layout/SmoothHeightBox'
import { useAuth } from '@/context/auth'
import { apiFetch } from '@/lib/api'
import { evaluatePasswordStrength } from '@/lib/password'
import { cn } from '@/lib/utils'
import { useTransitionNavigate } from '@/lib/view-transition'
import type { UserDTO } from '@/types'

type PanelId = 'login' | 'register'
type SweepDir = 'left' | 'right'

const SWEEP_CLASSES: Record<SweepDir, { exitClass: string; enterClass: string }> = {
  left: {
    exitClass: 'app-auth-field-exit-left',
    enterClass: 'app-auth-field-enter-from-right',
  },
  right: {
    exitClass: 'app-auth-field-exit-right',
    enterClass: 'app-auth-field-enter-from-left',
  },
}

const EXIT_CLEANUP_MS = 580

function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return false
  }
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

function SweepRow({
  index,
  dirClass,
  className,
  children,
}: {
  index: number
  dirClass: string
  className?: string
  children: ReactNode
}) {
  return (
    <div
      style={{ '--field-idx': index } as CSSProperties}
      className={cn(dirClass, className)}
    >
      {children}
    </div>
  )
}

interface TransitionState {
  activePanel: PanelId
  exitingPanel: PanelId | null
  direction: SweepDir
  transitionId: number
}

function AuthKineticHeading({
  transition,
  siteName,
}: {
  transition: TransitionState
  siteName: string
}) {
  const { activePanel, exitingPanel, transitionId } = transition
  const loginPrefix = '登录到'
  const registerPrefix = '注册'
  const isRegister = activePanel === 'register'
  const prefixExiting = exitingPanel !== null && exitingPanel !== activePanel

  const activePrefixRef = useRef<HTMLSpanElement | null>(null)
  const [prefixWidth, setPrefixWidth] = useState<number | undefined>(undefined)

  useLayoutEffect(() => {
    const el = activePrefixRef.current
    if (el) {
      setPrefixWidth(el.offsetWidth)
    }
  }, [activePanel])

  return (
    <h1 className="grid min-h-8 overflow-hidden text-center text-2xl font-semibold tracking-tight">
      <span className="col-start-1 row-start-1 flex flex-wrap items-baseline justify-center gap-x-1.5">
        <span
          style={{ width: prefixWidth !== undefined ? `${prefixWidth}px` : undefined }}
          className="inline-grid overflow-hidden align-bottom transition-[width] duration-350 ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none"
        >
          {prefixExiting && (
            <span
              key={`prefix-exit-${transitionId}`}
              aria-hidden="true"
              style={{ '--field-idx': 0 } as CSSProperties}
              className={cn(
                'pointer-events-none col-start-1 row-start-1 w-max whitespace-nowrap select-none',
                exitingPanel === 'login'
                  ? 'app-auth-field-exit-up'
                  : 'app-auth-field-exit-down',
              )}
            >
              {exitingPanel === 'login' ? loginPrefix : registerPrefix}
            </span>
          )}
          <span
            key={`prefix-enter-${transitionId}`}
            ref={activePrefixRef}
            style={{ '--field-idx': 0 } as CSSProperties}
            className={cn(
              'col-start-1 row-start-1 w-max whitespace-nowrap',
              prefixExiting &&
                (isRegister
                  ? 'app-auth-field-enter-from-bottom'
                  : 'app-auth-field-enter-from-top'),
            )}
          >
            {isRegister ? registerPrefix : loginPrefix}
          </span>
        </span>
        <span className="whitespace-nowrap">{siteName}</span>
      </span>
    </h1>
  )
}

const INPUT_CLASS =
  'h-11 rounded-full px-4 text-base md:h-9 md:rounded-lg md:px-3 md:text-sm'
const INPUT_GROUP_CLASS = 'h-11 rounded-full md:h-9 md:rounded-lg'
const ACTION_BTN_CLASS =
  'h-11 w-full rounded-full text-sm font-medium md:h-9 md:rounded-lg'

export function LoginPage() {
  const { bootstrap, setUser, refresh } = useAuth()
  const location = useLocation()
  const transitionNavigate = useTransitionNavigate()

  const mode: PanelId = location.pathname === '/register' ? 'register' : 'login'
  const allowRegistration = Boolean(bootstrap?.allow_registration)
  const siteName = bootstrap?.site_name || 'Kanadroute'

  const [username, setUsername] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [busy, setBusy] = useState(false)

  const [transition, setTransition] = useState<TransitionState>({
    activePanel: mode,
    exitingPanel: null,
    direction: 'left',
    transitionId: 0,
  })
  const cleanupTimerRef = useRef<number | null>(null)

  useEffect(() => {
    setShowPassword(false)
  }, [mode])

  useEffect(() => {
    if (mode === transition.activePanel) return

    if (cleanupTimerRef.current !== null) {
      window.clearTimeout(cleanupTimerRef.current)
      cleanupTimerRef.current = null
    }

    const dir: SweepDir =
      transition.activePanel === 'login' && mode === 'register' ? 'left' : 'right'

    if (prefersReducedMotion()) {
      setTransition((prev) => ({
        activePanel: mode,
        exitingPanel: null,
        direction: dir,
        transitionId: prev.transitionId + 1,
      }))
      return
    }

    setTransition((prev) => ({
      activePanel: mode,
      exitingPanel: prev.activePanel,
      direction: dir,
      transitionId: prev.transitionId + 1,
    }))

    cleanupTimerRef.current = window.setTimeout(() => {
      cleanupTimerRef.current = null
      setTransition((prev) =>
        prev.exitingPanel === null ? prev : { ...prev, exitingPanel: null },
      )
    }, EXIT_CLEANUP_MS)
  }, [mode, transition.activePanel])

  useEffect(() => {
    return () => {
      if (cleanupTimerRef.current !== null) {
        window.clearTimeout(cleanupTimerRef.current)
      }
    }
  }, [])

  if (mode === 'register' && !allowRegistration) {
    return <Navigate to="/login" replace />
  }

  const strength = evaluatePasswordStrength(password)

  const submitLogin = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      const res = await apiFetch<{ user: UserDTO }>('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ username, password }),
      })
      setUser(res.user)
      await refresh()
      toast.success('登录成功')
      transitionNavigate('/')
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '操作失败')
    } finally {
      setBusy(false)
    }
  }

  const submitRegister = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      const res = await apiFetch<{ user: UserDTO }>('/api/auth/register', {
        method: 'POST',
        body: JSON.stringify({ username, email: email || null, password }),
      })
      setUser(res.user)
      await refresh()
      toast.success('注册成功')
      transitionNavigate('/')
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '操作失败')
    } finally {
      setBusy(false)
    }
  }

  const renderPanel = (
    panel: PanelId,
    { role, dirClass }: { role: 'idle' | 'enter' | 'exit'; dirClass: string },
  ) => {
    const isExit = role === 'exit'
    const idPrefix = isExit ? 'exit-' : ''
    const noop = () => undefined
    const preventSubmit = (e: React.FormEvent) => e.preventDefault()
    const tabIdx = isExit ? -1 : 0

    if (panel === 'login') {
      return (
        <div className="flex flex-col gap-5">
          <form onSubmit={isExit ? preventSubmit : submitLogin} className="flex flex-col gap-5">
            <FieldGroup className="gap-4">
              <SweepRow index={0} dirClass={dirClass}>
                <Field>
                  <FieldLabel htmlFor={`${idPrefix}login-user`}>用户名</FieldLabel>
                  <Input
                    id={`${idPrefix}login-user`}
                    name={isExit ? undefined : 'username'}
                    autoComplete={isExit ? 'off' : 'username'}
                    spellCheck={false}
                    autoCapitalize="none"
                    autoCorrect="off"
                    enterKeyHint="next"
                    placeholder="输入用户名"
                    value={username}
                    onChange={isExit ? noop : (e) => setUsername(e.target.value)}
                    required={!isExit}
                    disabled={isExit}
                    tabIndex={tabIdx}
                    className={INPUT_CLASS}
                  />
                </Field>
              </SweepRow>

              <SweepRow index={1} dirClass={dirClass}>
                <Field>
                  <FieldLabel htmlFor={`${idPrefix}login-pwd`}>密码</FieldLabel>
                  <InputGroup className={INPUT_GROUP_CLASS}>
                    <InputGroupInput
                      id={`${idPrefix}login-pwd`}
                      name={isExit ? undefined : 'password'}
                      type={showPassword ? 'text' : 'password'}
                      autoComplete={isExit ? 'off' : 'current-password'}
                      enterKeyHint="done"
                      placeholder="输入登录密码"
                      value={password}
                      onChange={isExit ? noop : (e) => setPassword(e.target.value)}
                      required={!isExit}
                      disabled={isExit}
                      tabIndex={tabIdx}
                      className="h-full px-4 text-base md:px-3 md:text-sm"
                    />
                    <InputGroupAddon align="inline-end" className="pr-1.5">
                      <InputGroupButton
                        aria-label={showPassword ? '隐藏密码' : '显示密码'}
                        disabled={isExit}
                        tabIndex={tabIdx}
                        onClick={isExit ? noop : () => setShowPassword((prev) => !prev)}
                      >
                        {showPassword ? <EyeOffIcon /> : <EyeIcon />}
                      </InputGroupButton>
                    </InputGroupAddon>
                  </InputGroup>
                </Field>
              </SweepRow>
            </FieldGroup>

            <SweepRow index={2} dirClass={dirClass}>
              <Button
                type="submit"
                disabled={isExit || busy}
                tabIndex={tabIdx}
                className={ACTION_BTN_CLASS}
              >
                {!isExit && busy && <Spinner data-icon="inline-start" />}
                登录控制台
              </Button>
            </SweepRow>
          </form>

          {allowRegistration && (
            <SweepRow index={3} dirClass={dirClass}>
              <p className="text-center text-sm text-muted-foreground">
                还没有账号？{' '}
                <Link
                  to="/register"
                  tabIndex={tabIdx}
                  onClick={isExit ? (e) => e.preventDefault() : undefined}
                  className="font-medium text-foreground underline underline-offset-4 hover:text-primary"
                >
                  注册新用户
                </Link>
              </p>
            </SweepRow>
          )}
        </div>
      )
    }

    return (
      <div className="flex flex-col gap-5">
        <form onSubmit={isExit ? preventSubmit : submitRegister} className="flex flex-col gap-5">
          <FieldGroup className="gap-4">
            <SweepRow index={0} dirClass={dirClass}>
              <Field>
                <FieldLabel htmlFor={`${idPrefix}reg-user`}>用户名</FieldLabel>
                <Input
                  id={`${idPrefix}reg-user`}
                  name={isExit ? undefined : 'username'}
                  autoComplete={isExit ? 'off' : 'username'}
                  spellCheck={false}
                  autoCapitalize="none"
                  autoCorrect="off"
                  enterKeyHint="next"
                  placeholder="至少 2 个字符"
                  value={username}
                  onChange={isExit ? noop : (e) => setUsername(e.target.value)}
                  required={!isExit}
                  minLength={2}
                  disabled={isExit}
                  tabIndex={tabIdx}
                  className={INPUT_CLASS}
                />
              </Field>
            </SweepRow>

            <SweepRow index={1} dirClass={dirClass}>
              <Field>
                <FieldLabel htmlFor={`${idPrefix}reg-email`}>邮箱（可选）</FieldLabel>
                <Input
                  id={`${idPrefix}reg-email`}
                  name={isExit ? undefined : 'email'}
                  type="email"
                  autoComplete={isExit ? 'off' : 'email'}
                  spellCheck={false}
                  enterKeyHint="next"
                  placeholder="name@example.com"
                  value={email}
                  onChange={isExit ? noop : (e) => setEmail(e.target.value)}
                  disabled={isExit}
                  tabIndex={tabIdx}
                  className={INPUT_CLASS}
                />
              </Field>
            </SweepRow>

            <SweepRow index={2} dirClass={dirClass}>
              <Field>
                <FieldLabel htmlFor={`${idPrefix}reg-pwd`}>密码</FieldLabel>
                <InputGroup className={INPUT_GROUP_CLASS}>
                  <InputGroupInput
                    id={`${idPrefix}reg-pwd`}
                    name={isExit ? undefined : 'new-password'}
                    type={showPassword ? 'text' : 'password'}
                    autoComplete={isExit ? 'off' : 'new-password'}
                    enterKeyHint="done"
                    placeholder="至少 6 位字符"
                    value={password}
                    onChange={isExit ? noop : (e) => setPassword(e.target.value)}
                    required={!isExit}
                    minLength={6}
                    disabled={isExit}
                    tabIndex={tabIdx}
                    className="h-full px-4 text-base md:px-3 md:text-sm"
                  />
                  <InputGroupAddon align="inline-end" className="pr-1.5">
                    <InputGroupButton
                      aria-label={showPassword ? '隐藏密码' : '显示密码'}
                      disabled={isExit}
                      tabIndex={tabIdx}
                      onClick={isExit ? noop : () => setShowPassword((prev) => !prev)}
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
            </SweepRow>
          </FieldGroup>

          <SweepRow index={3} dirClass={dirClass}>
            <Button
              type="submit"
              disabled={isExit || busy}
              tabIndex={tabIdx}
              className={ACTION_BTN_CLASS}
            >
              {!isExit && busy && <Spinner data-icon="inline-start" />}
              创建账号并登录
            </Button>
          </SweepRow>
        </form>

        <SweepRow index={4} dirClass={dirClass}>
          <p className="text-center text-sm text-muted-foreground">
            已有账号？{' '}
            <Link
              to="/login"
              tabIndex={tabIdx}
              onClick={isExit ? (e) => e.preventDefault() : undefined}
              className="font-medium text-foreground underline underline-offset-4 hover:text-primary"
            >
              返回登录
            </Link>
          </p>
        </SweepRow>
      </div>
    )
  }

  const { exitClass, enterClass } = SWEEP_CLASSES[transition.direction]

  return (
    <AuthStage wallpapers={bootstrap?.auth_wallpapers} siteName={siteName}>
      <div className="flex flex-col gap-6">
        <div className="flex flex-col items-center text-center">
          <AuthKineticHeading transition={transition} siteName={siteName} />
        </div>

        <SmoothHeightBox transitionKey={transition.activePanel}>
          <div className={cn('relative', transition.exitingPanel && '-mx-2 overflow-hidden px-2')}>
            {transition.exitingPanel && (
              <div
                key={`exit-${transition.transitionId}`}
                aria-hidden="true"
                className="pointer-events-none absolute inset-x-0 top-0 select-none"
              >
                {renderPanel(transition.exitingPanel, {
                  role: 'exit',
                  dirClass: exitClass,
                })}
              </div>
            )}

            <div key={`enter-${transition.transitionId}`} className="relative">
              {renderPanel(transition.activePanel, {
                role: transition.exitingPanel ? 'enter' : 'idle',
                dirClass: transition.exitingPanel ? enterClass : '',
              })}
            </div>
          </div>
        </SmoothHeightBox>
      </div>
    </AuthStage>
  )
}
