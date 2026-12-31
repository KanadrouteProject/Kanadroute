import { useEffect, useState, type ReactNode } from 'react'
import { ActivityIcon } from 'lucide-react'
import { Toaster } from '@/components/ui/sonner'
import { ThemeToggle } from '@/components/theme-toggle'
import {
  DEFAULT_AUTH_WALLPAPERS,
  WallpaperBackdrop,
} from '@/components/layout/WallpaperBackdrop'
import type { AuthWallpapersConfig } from '@/types'

function useIsDesktopAuth(): boolean {
  const [isDesktop, setIsDesktop] = useState(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
      return false
    }
    return window.matchMedia('(min-width: 1024px)').matches
  })

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return
    const mql = window.matchMedia('(min-width: 1024px)')
    const onChange = (event: MediaQueryListEvent) => setIsDesktop(event.matches)
    setIsDesktop(mql.matches)
    mql.addEventListener('change', onChange)
    return () => mql.removeEventListener('change', onChange)
  }, [])

  return isDesktop
}

interface AuthStageProps {
  wallpapers?: AuthWallpapersConfig | null
  siteName?: string
  children: ReactNode
}

export function AuthStage({ wallpapers, siteName = 'Kanadroute', children }: AuthStageProps) {
  const isDesktop = useIsDesktopAuth()
  const resolved = wallpapers?.items?.length ? wallpapers : DEFAULT_AUTH_WALLPAPERS

  return (
    <div
      data-auth-stage=""
      className="relative flex min-h-screen w-full overflow-hidden bg-background"
    >
      {isDesktop && (
        <>
          <WallpaperBackdrop
            config={resolved}
            interactive
            blurMode="ltr"
            className="absolute inset-y-0 left-0 w-[64%]"
          />
          <div
            aria-hidden="true"
            className="app-auth-veil pointer-events-none absolute inset-0"
          />
        </>
      )}

      <div className="absolute top-5 right-5 z-20 flex items-center gap-1 lg:top-6 lg:right-6">
        <ThemeToggle />
      </div>

      <div className="relative z-10 flex min-h-screen w-full flex-col lg:ml-auto lg:w-1/2">
        <main className="flex flex-1 items-start justify-center px-6 pt-[clamp(4.5rem,14svh,7.75rem)] pb-12 lg:px-10 lg:pt-[clamp(5rem,17svh,10.5rem)]">
          <div className="app-auth-enter flex w-full max-w-[360px] flex-col gap-5">
            <div className="flex flex-col items-center">
              <div
                title={siteName}
                className="flex size-12 items-center justify-center rounded-2xl bg-primary text-primary-foreground shadow-sm"
              >
                <ActivityIcon className="size-5" aria-hidden="true" />
              </div>
            </div>
            {children}
          </div>
        </main>
      </div>

      <Toaster position="bottom-right" closeButton richColors />
    </div>
  )
}
