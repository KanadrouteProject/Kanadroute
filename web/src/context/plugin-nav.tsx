import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { useAuth } from '@/context/auth'
import { useInstances } from '@/context/instances'
import { apiFetch } from '@/lib/api'
import type { PluginNavItemDTO } from '@/types'

interface PluginNavContextValue {
  items: PluginNavItemDTO[]
  loading: boolean
  refreshPluginNav: () => Promise<PluginNavItemDTO[]>
}

const PluginNavContext = createContext<PluginNavContextValue | null>(null)

export function PluginNavProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth()
  const { activeId } = useInstances()
  const isAdmin = user?.role === 'admin' || user?.role === 'root'
  const [items, setItems] = useState<PluginNavItemDTO[]>([])
  const [loading, setLoading] = useState(false)

  const refreshPluginNav = useCallback(async (): Promise<PluginNavItemDTO[]> => {
    if (!isAdmin) {
      setItems([])
      return []
    }
    setLoading(true)
    try {
      const res = await apiFetch<{ items: PluginNavItemDTO[] }>('/api/plugins/navigation')
      setItems(res.items)
      return res.items
    } catch {
      return []
    } finally {
      setLoading(false)
    }
  }, [isAdmin])

  useEffect(() => {
    if (!isAdmin) {
      setItems([])
      return
    }
    void refreshPluginNav()
  }, [isAdmin, refreshPluginNav, activeId])

  return (
    <PluginNavContext.Provider value={{ items, loading, refreshPluginNav }}>
      {children}
    </PluginNavContext.Provider>
  )
}

export function usePluginNav(): PluginNavContextValue {
  const ctx = useContext(PluginNavContext)
  if (!ctx) {
    throw new Error('usePluginNav must be used within PluginNavProvider')
  }
  return ctx
}
