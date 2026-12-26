import {
  INSTANCE_HEADER,
  LOCAL_INSTANCE_ID,
  isProxyableApiPath,
  readActiveInstanceId,
} from '@/lib/instance'

export class ApiError extends Error {
  status: number
  payload: unknown

  constructor(status: number, message: string, payload?: unknown) {
    super(message)
    this.status = status
    this.payload = payload
  }
}

export async function apiFetch<T = unknown>(
  url: string,
  init: RequestInit = {},
): Promise<T> {
  const headers = new Headers(init.headers)
  if (!(init.body instanceof FormData) && init.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  const activeInstance = readActiveInstanceId()
  if (
    activeInstance !== LOCAL_INSTANCE_ID &&
    isProxyableApiPath(url) &&
    !headers.has(INSTANCE_HEADER)
  ) {
    headers.set(INSTANCE_HEADER, activeInstance)
  }
  const resp = await fetch(url, {
    credentials: 'include',
    ...init,
    headers,
  })
  const text = await resp.text()
  let data: unknown = null
  if (text) {
    try {
      data = JSON.parse(text)
    } catch {
      data = text
    }
  }
  if (!resp.ok) {
    let msg = `HTTP ${resp.status}`
    if (data && typeof data === 'object') {
      const d = data as Record<string, unknown>
      if (typeof d.detail === 'string') msg = d.detail
      else if (d.detail && typeof d.detail === 'object' && 'message' in d.detail) {
        msg = String((d.detail as Record<string, unknown>).message)
      } else if (d.error && typeof d.error === 'object' && 'message' in d.error) {
        msg = String((d.error as Record<string, unknown>).message)
      } else if (typeof d.error === 'string') {
        msg = d.error
      }
    }
    throw new ApiError(resp.status, msg, data)
  }
  return data as T
}
