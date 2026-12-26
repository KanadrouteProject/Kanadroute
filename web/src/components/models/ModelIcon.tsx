import { useEffect, useState } from 'react'
import { useTheme } from 'next-themes'
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar'
import { cn } from '@/lib/utils'

interface ModelIconProps {
  model: string
  iconUrl?: string | null
  className?: string
  size?: 'sm' | 'default' | 'lg'
}

function withTheme(iconUrl: string, theme: string | undefined): string {
  const url = new URL(iconUrl, window.location.origin)
  url.searchParams.set('theme', theme === 'dark' ? 'dark' : 'light')
  url.searchParams.set('v', 'color')
  return `${url.pathname}${url.search}`
}

export function ModelIcon({ model, iconUrl, className, size = 'default' }: ModelIconProps) {
  const { resolvedTheme } = useTheme()
  const [failed, setFailed] = useState(false)
  const label = (model || '?').replace(/^.*\//, '').slice(0, 2).toUpperCase()
  const src = iconUrl ? withTheme(iconUrl, resolvedTheme) : null
  const showImage = Boolean(src) && !failed

  useEffect(() => {
    setFailed(false)
  }, [src])

  return (
    <Avatar size={size} className={cn('rounded-md bg-background after:rounded-md', className)}>
      {showImage && (
        <AvatarImage
          src={src ?? undefined}
          alt=""
          className="rounded-md object-contain p-0.5"
          onError={() => setFailed(true)}
        />
      )}
      <AvatarFallback className="rounded-md text-[10px] font-medium">{label}</AvatarFallback>
    </Avatar>
  )
}
