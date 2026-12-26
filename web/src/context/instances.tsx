import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useAuth } from '@/context/auth'
import { apiFetch } from '@/lib/api'
import { LOCAL_INSTANCE_ID, readActiveInstanceId, writeActiveInstanceId } from '@/lib/instance'
import type { LocalInstanceDTO, RemoteInstanceDTO } from '@/types'

interface InstancesContextValue {
  local: LocalInstanceDTO
  remotes: RemoteInstanceDTO[]
  activeId: string
  activeName: string
  activeRemote: RemoteInstanceDTO | null
  loading: boolean
  refreshInstances: () => Promise<void>
  switchInstance: (id: string) => void
}

const InstancesContext = createContext<InstancesContextValue | null>(null)

export function InstancesProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth()
  const isAdmin = user?.role === 'admin' || user?.role === 'root'
  const [local, setLocal] = useState<LocalInstanceDTO>({ id: LOCAL_INSTANCE_ID, name: '本机', status: 'online' })
  const [remotes, setRemotes] = useState<RemoteInstanceDTO[]>([])
  const [activeId, setActiveId] = useState(() => readActiveInstanceId())
  const [loading, setLoading] = useState(false)

  const refreshInstances = useCallback(async () => {
    if (!isAdmin) {
      setRemotes([])
      return
    }
    setLoading(true)
    try {
      const res = await apiFetch<{ local: LocalInstanceDTO; remotes: RemoteInstanceDTO[] }>('/api/instance/remotes')
      setLocal(res.local)
      setRemotes(res.remotes)
      const current = readActiveInstanceId()
      if (current !== LOCAL_INSTANCE_ID && !res.remotes.some((item) => item.id === current)) {
        writeActiveInstanceId(LOCAL_INSTANCE_ID)
        setActiveId(LOCAL_INSTANCE_ID)
      }
    } catch {
      setRemotes([])
    } finally {
      setLoading(false)
    }
  }, [isAdmin])

  useEffect(() => {
    if (!isAdmin) {
      writeActiveInstanceId(LOCAL_INSTANCE_ID)
      setActiveId(LOCAL_INSTANCE_ID)
      setRemotes([])
      return
    }
    void refreshInstances()
  }, [isAdmin, refreshInstances])

  const switchInstance = useCallback((id: string) => {
    const next = id || LOCAL_INSTANCE_ID
    writeActiveInstanceId(next)
    setActiveId(next)
  }, [])

  const activeRemote = useMemo(
    () => remotes.find((item) => item.id === activeId) ?? null,
    [activeId, remotes],
  )
  const activeName = activeRemote?.name || local.name || '本机'

  return (
    <InstancesContext.Provider
      value={{
        local,
        remotes,
        activeId,
        activeName,
        activeRemote,
        loading,
        refreshInstances,
        switchInstance,
      }}
    >
      {children}
    </InstancesContext.Provider>
  )
}

export function useInstances(): InstancesContextValue {
  const ctx = useContext(InstancesContext)
  if (!ctx) {
    throw new Error('useInstances must be used within InstancesProvider')
  }
  return ctx
}
