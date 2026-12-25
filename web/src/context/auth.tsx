import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { apiFetch } from '@/lib/api'
import type { BootstrapInfo, UserDTO } from '@/types'

interface AuthState {
  bootstrap: BootstrapInfo | null
  user: UserDTO | null
  loading: boolean
  refresh: () => Promise<void>
  logout: () => Promise<void>
  setUser: (u: UserDTO | null) => void
}

const AuthContext = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [bootstrap, setBootstrap] = useState<BootstrapInfo | null>(null)
  const [user, setUser] = useState<UserDTO | null>(null)
  const [loading, setLoading] = useState(true)

  const refresh = useCallback(async () => {
    setLoading((prev) => (prev ? true : false))
    try {
      const boot = await apiFetch<BootstrapInfo>('/api/auth/bootstrap')
      setBootstrap(boot)
      if (!boot.initialized) {
        setUser(null)
        return
      }
      try {
        const me = await apiFetch<{ user: UserDTO }>('/api/auth/me')
        setUser(me.user)
      } catch {
        setUser(null)
      }
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  const logout = useCallback(async () => {
    await apiFetch('/api/auth/logout', { method: 'POST' }).catch(() => undefined)
    setUser(null)
  }, [])

  return (
    <AuthContext.Provider value={{ bootstrap, user, loading, refresh, logout, setUser }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider')
  return ctx
}
