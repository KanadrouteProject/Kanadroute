import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { useAuth } from '@/context/auth'
import { useInstances } from '@/context/instances'
import { apiFetch } from '@/lib/api'
import type { GroupDTO } from '@/types'

interface GroupsContextValue {
  groups: GroupDTO[]
  loading: boolean
  refreshGroups: () => Promise<GroupDTO[]>
}

const GroupsContext = createContext<GroupsContextValue | null>(null)

export function GroupsProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth()
  const { activeId } = useInstances()
  const isAdmin = user?.role === 'admin' || user?.role === 'root'
  const [groups, setGroups] = useState<GroupDTO[]>([])
  const [loading, setLoading] = useState(false)

  const refreshGroups = useCallback(async (): Promise<GroupDTO[]> => {
    if (!isAdmin) {
      setGroups([])
      return []
    }
    setLoading(true)
    try {
      const res = await apiFetch<{ groups: GroupDTO[] }>('/api/admin/groups')
      setGroups(res.groups)
      return res.groups
    } catch {
      return []
    } finally {
      setLoading(false)
    }
  }, [isAdmin])

  useEffect(() => {
    if (!isAdmin) {
      setGroups([])
      return
    }
    void refreshGroups()
  }, [isAdmin, refreshGroups, activeId])

  return (
    <GroupsContext.Provider value={{ groups, loading, refreshGroups }}>
      {children}
    </GroupsContext.Provider>
  )
}

export function useGroups(): GroupsContextValue {
  const ctx = useContext(GroupsContext)
  if (!ctx) {
    throw new Error('useGroups must be used within GroupsProvider')
  }
  return ctx
}
