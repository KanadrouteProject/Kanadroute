export const INSTANCE_COOKIE = 'kr_active_instance'
export const INSTANCE_HEADER = 'X-Kanadroute-Instance'
export const LOCAL_INSTANCE_ID = 'local'

const PROXY_PREFIXES = [
  '/api/instance/info',
  '/api/accounts',
  '/api/admin/groups',
  '/api/admin/models',
  '/api/admin/routes',
  '/api/plugins',
  '/api/tasks',
]

export function readActiveInstanceId(): string {
  if (typeof document === 'undefined') return LOCAL_INSTANCE_ID
  const parts = document.cookie.split(';')
  for (const part of parts) {
    const [rawKey, ...rest] = part.trim().split('=')
    if (rawKey === INSTANCE_COOKIE) {
      const value = decodeURIComponent(rest.join('=') || '').trim()
      return value || LOCAL_INSTANCE_ID
    }
  }
  return LOCAL_INSTANCE_ID
}

export function writeActiveInstanceId(id: string): void {
  if (typeof document === 'undefined') return
  if (!id || id === LOCAL_INSTANCE_ID) {
    document.cookie = `${INSTANCE_COOKIE}=; path=/; max-age=0; SameSite=Strict`
    return
  }
  document.cookie = `${INSTANCE_COOKIE}=${encodeURIComponent(id)}; path=/; SameSite=Strict`
}

export function isProxyableApiPath(url: string): boolean {
  const path = url.split('?')[0] || ''
  return PROXY_PREFIXES.some((prefix) => path === prefix || path.startsWith(`${prefix}/`))
}
