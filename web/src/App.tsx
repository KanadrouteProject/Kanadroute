import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { SidebarInset, SidebarProvider } from '@/components/ui/sidebar'
import { Toaster } from '@/components/ui/sonner'
import { TooltipProvider } from '@/components/ui/tooltip'
import { Spinner } from '@/components/ui/spinner'
import { ThemeProvider } from '@/components/theme-provider'
import { AuthProvider, useAuth } from '@/context/auth'
import { GroupsProvider } from '@/context/groups'
import { InstancesProvider, useInstances } from '@/context/instances'
import { PluginNavProvider } from '@/context/plugin-nav'
import { InstanceContextBanner } from '@/components/layout/InstanceContextBanner'
import { AppSidebar } from '@/components/layout/AppSidebar'
import { TopBar } from '@/components/layout/TopBar'
import { SetupRootPage } from '@/pages/SetupRoot'
import { LoginPage } from '@/pages/Login'
import { DashboardPage } from '@/pages/Dashboard'
import { PlaygroundPage } from '@/pages/Playground'
import { ModelSquarePage } from '@/pages/ModelSquare'
import { ModelLeaderboardPage } from '@/pages/ModelLeaderboard'
import { TokensPage } from '@/pages/Tokens'
import { LogsPage } from '@/pages/Logs'
import { BillingPage } from '@/pages/Billing'
import { AdminPluginsPage } from '@/pages/admin/Plugins'
import { AdminAccountsPage } from '@/pages/admin/Accounts'
import { AdminRoutingPage } from '@/pages/admin/Routing'
import { AdminUsersPage } from '@/pages/admin/Users'
import { AdminGroupsPage } from '@/pages/admin/Groups'
import { PluginBuiltinPage } from '@/pages/admin/PluginBuiltinPage'
import { AdminSystemPage } from '@/pages/admin/System'

function AuthenticatedLayout() {
  const { user, bootstrap, loading } = useAuth()
  const location = useLocation()

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Spinner />
      </div>
    )
  }

  if (bootstrap && !bootstrap.initialized) {
    return (
      <Routes>
        <Route path="/setup" element={<SetupRootPage />} />
        <Route path="*" element={<Navigate to="/setup" replace />} />
      </Routes>
    )
  }

  if (!user) {
    return (
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    )
  }

  const isAdmin = user.role === 'admin' || user.role === 'root'

  return (
    <InstancesProvider>
      <GroupsProvider>
        <PluginNavProvider>
          <SidebarProvider>
            <AppSidebar />
            <SidebarInset>
              <TopBar />
              <main
                data-vt-main
                data-page-focus
                tabIndex={-1}
                className="flex flex-1 flex-col p-4 outline-none md:p-6"
              >
                <AuthenticatedMain isAdmin={isAdmin} pathname={location.pathname} />
              </main>
            </SidebarInset>
          </SidebarProvider>
        </PluginNavProvider>
      </GroupsProvider>
    </InstancesProvider>
  )
}

function AuthenticatedMain({ isAdmin, pathname }: { isAdmin: boolean; pathname: string }) {
  const { activeId } = useInstances()
  return (
    <>
      {isAdmin && <InstanceContextBanner />}
      <div key={`${pathname}:${activeId}`} className="kr-page-enter flex flex-1 flex-col">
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
    </>
  )
}

export default function App() {
  return (
    <ThemeProvider>
      <TooltipProvider>
        <BrowserRouter>
          <AuthProvider>
            <AuthenticatedLayout />
            <Toaster position="bottom-right" richColors />
          </AuthProvider>
        </BrowserRouter>
      </TooltipProvider>
    </ThemeProvider>
  )
}
