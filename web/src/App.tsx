import { lazy, Suspense, useRef, type ComponentType } from 'react'
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { SidebarInset, SidebarProvider } from '@/components/ui/sidebar'
import { Toaster } from '@/components/ui/sonner'
import { TooltipProvider } from '@/components/ui/tooltip'
import { Spinner } from '@/components/ui/spinner'
import { ThemeProvider } from '@/components/theme-provider'
import { AuthProvider, useAuth } from '@/context/auth'
import { GroupsProvider } from '@/context/groups'
import { PluginNavProvider } from '@/context/plugin-nav'
import { AppSidebar } from '@/components/layout/AppSidebar'
import { MobileBottomNav } from '@/components/layout/MobileBottomNav'
import { SmoothPageHeight } from '@/components/layout/SmoothPageHeight'
import { TopBar } from '@/components/layout/TopBar'
import { TopLoadingBar } from '@/components/layout/TopLoadingBar'
import { getMobileDockItems, isNavItemMatch, MOBILE_NAV_CONFIG } from '@/lib/nav'
import { SetupRootPage } from '@/pages/SetupRoot'
import { LoginPage } from '@/pages/Login'

function PageLoadError() {
  return (
    <div role="alert" className="m-auto flex flex-col items-center gap-3">
      <p>页面加载失败，请刷新重试。</p>
      <Button variant="outline" onClick={() => window.location.reload()}>
        刷新页面
      </Button>
    </div>
  )
}

function lazyPage<Name extends string>(
  name: Name,
  load: () => Promise<Record<Name, ComponentType>>,
) {
  return lazy(async () => {
    try {
      const module = await load()
      return { default: module[name] }
    } catch {
      return { default: PageLoadError }
    }
  })
}

const DashboardPage = lazyPage('DashboardPage', () => import('@/pages/Dashboard'))
const PlaygroundPage = lazyPage('PlaygroundPage', () => import('@/pages/Playground'))
const ModelSquarePage = lazyPage('ModelSquarePage', () => import('@/pages/ModelSquare'))
const ModelLeaderboardPage = lazyPage('ModelLeaderboardPage', () => import('@/pages/ModelLeaderboard'))
const TokensPage = lazyPage('TokensPage', () => import('@/pages/Tokens'))
const LogsPage = lazyPage('LogsPage', () => import('@/pages/Logs'))
const BillingPage = lazyPage('BillingPage', () => import('@/pages/Billing'))
const AdminPluginsPage = lazyPage('AdminPluginsPage', () => import('@/pages/admin/Plugins'))
const AdminAccountsPage = lazyPage('AdminAccountsPage', () => import('@/pages/admin/Accounts'))
const AdminRoutingPage = lazyPage('AdminRoutingPage', () => import('@/pages/admin/Routing'))
const AdminUsersPage = lazyPage('AdminUsersPage', () => import('@/pages/admin/Users'))
const AdminGroupsPage = lazyPage('AdminGroupsPage', () => import('@/pages/admin/Groups'))
const PluginBuiltinPage = lazyPage('PluginBuiltinPage', () => import('@/pages/admin/PluginBuiltinPage'))
const AdminSystemPage = lazyPage('AdminSystemPage', () => import('@/pages/admin/System'))

type PageAnimClass =
  | 'app-page-enter'
  | 'app-page-slide-from-right'
  | 'app-page-slide-from-left'

function resolveCurrentDockIndex(pathname: string, isAdmin: boolean): number {
  const isWideMobile =
    typeof window === 'undefined' || typeof window.matchMedia !== 'function'
      ? true
      : window.matchMedia(`(min-width: ${MOBILE_NAV_CONFIG.wideBreakpointPx}px)`).matches
  const dockItems = getMobileDockItems(isAdmin, isWideMobile)
  return dockItems.findIndex((item) => isNavItemMatch(item, pathname))
}

function PageToasterViewport() {
  return (
    <div className="pointer-events-none sticky top-14 z-60 col-start-1 row-start-1 h-[calc(100svh-3.5rem)] max-h-full w-full p-4 pb-[calc(5.5rem+env(safe-area-inset-bottom))] md:pb-4">
      <div data-page-toaster="" className="relative size-full">
        <Toaster
          position="bottom-right"
          closeButton
          richColors
          offset={0}
          mobileOffset={0}
        />
      </div>
    </div>
  )
}

function ConsoleLayout() {
  const { user, bootstrap, loading } = useAuth()
  const location = useLocation()
  const prevRouteRef = useRef<{ key: string; dockIndex: number } | null>(null)
  const pageAnimRef = useRef<PageAnimClass>('app-page-enter')

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Spinner />
      </div>
    )
  }

  if (bootstrap && !bootstrap.initialized) {
    return <Navigate to="/setup" replace />
  }

  if (!user) {
    return <Navigate to="/login" replace />
  }

  const isAdmin = user.role === 'admin' || user.role === 'root'
  const routeKey = location.pathname
  const currentDockIndex = resolveCurrentDockIndex(location.pathname, isAdmin)

  if (prevRouteRef.current?.key !== routeKey) {
    const prev = prevRouteRef.current
    if (
      prev !== null &&
      prev.dockIndex >= 0 &&
      currentDockIndex >= 0 &&
      prev.dockIndex !== currentDockIndex
    ) {
      pageAnimRef.current =
        currentDockIndex > prev.dockIndex
          ? 'app-page-slide-from-right'
          : 'app-page-slide-from-left'
    } else {
      pageAnimRef.current = 'app-page-enter'
    }
    prevRouteRef.current = { key: routeKey, dockIndex: currentDockIndex }
  }

  return (
    <GroupsProvider>
      <PluginNavProvider>
        <SidebarProvider>
          <AppSidebar />
          <SidebarInset>
            <TopBar />
            <div className="grid flex-1">
              <main
                data-page-focus
                tabIndex={-1}
                className="relative z-0 col-start-1 row-start-1 flex min-w-0 flex-col overflow-x-clip p-4 pb-[calc(5.75rem+env(safe-area-inset-bottom))] outline-none md:p-6"
              >
                <SmoothPageHeight routeKey={routeKey}>
                  <Suspense
                    fallback={
                      <div className="flex min-h-[40svh] items-center justify-center">
                        <Spinner aria-label="正在加载页面" />
                      </div>
                    }
                  >
                    <div key={routeKey} className={`${pageAnimRef.current} flex flex-col`}>
                      <Routes>
                        <Route path="/" element={<DashboardPage />} />
                        <Route path="/playground" element={<PlaygroundPage />} />
                        <Route path="/models" element={<ModelSquarePage />} />
                        <Route path="/leaderboard" element={<ModelLeaderboardPage />} />
                        <Route path="/tokens" element={<TokensPage />} />
                        <Route path="/logs" element={<LogsPage />} />
                        <Route path="/billing" element={<BillingPage />} />
                        {isAdmin && (
                          <>
                            <Route path="/admin/plugins" element={<AdminPluginsPage />} />
                            <Route path="/admin/accounts" element={<AdminAccountsPage />} />
                            <Route path="/admin/p/:pluginId/:pageId" element={<PluginBuiltinPage />} />
                            <Route path="/admin/routing" element={<AdminRoutingPage />} />
                            <Route path="/admin/users" element={<AdminUsersPage />} />
                            <Route path="/admin/groups" element={<AdminGroupsPage />} />
                            <Route path="/admin/groups/:groupId" element={<AdminGroupsPage />} />
                            <Route path="/admin/system" element={<AdminSystemPage />} />
                          </>
                        )}
                        <Route path="*" element={<Navigate to="/" replace />} />
                      </Routes>
                    </div>
                  </Suspense>
                </SmoothPageHeight>
              </main>
              <PageToasterViewport />
            </div>
          </SidebarInset>
          <MobileBottomNav />
        </SidebarProvider>
      </PluginNavProvider>
    </GroupsProvider>
  )
}

export default function App() {
  return (
    <ThemeProvider>
      <TooltipProvider>
        <BrowserRouter>
          <AuthProvider>
            <TopLoadingBar />
            <Routes>
              <Route path="/setup" element={<SetupRootPage />} />
              <Route element={<LoginPage />}>
                <Route path="/login" element={null} />
                <Route path="/register" element={null} />
              </Route>
              <Route path="/*" element={<ConsoleLayout />} />
            </Routes>
          </AuthProvider>
        </BrowserRouter>
      </TooltipProvider>
    </ThemeProvider>
  )
}
