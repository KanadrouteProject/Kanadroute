import { pageLoading } from '@/lib/page-loading'

export class ApiError extends Error {
  status: number
  payload: unknown

  constructor(status: number, message: string, payload?: unknown) {
    super(message)
    this.status = status
    this.payload = payload
  }
}

export interface ApiFetchInit extends RequestInit {
  skipLoadingBar?: boolean
}

export async function apiFetch<T = unknown>(
  url: string,
  init: ApiFetchInit = {},
): Promise<T> {
  const { skipLoadingBar = false, ...requestInit } = init
  const headers = new Headers(requestInit.headers)
  if (!(requestInit.body instanceof FormData) && requestInit.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  if (!skipLoadingBar) {
    pageLoading.start()
  }
  try {
    const resp = await fetch(url, {
      credentials: 'include',
      ...requestInit,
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
  } finally {
    if (!skipLoadingBar) {
      pageLoading.done()
    }
  }
}
