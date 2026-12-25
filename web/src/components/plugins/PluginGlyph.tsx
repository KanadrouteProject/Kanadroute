import { useState } from 'react'
import { resolvePluginIcon } from '@/components/plugins/plugin-icons'
import { cn } from '@/lib/utils'

interface PluginGlyphProps {
  iconUrl?: string | null
  icon?: string | null
  alt?: string
  className?: string
}

export function PluginGlyph({ iconUrl, icon, alt = '', className }: PluginGlyphProps) {
  const [failed, setFailed] = useState(false)
  if (iconUrl && !failed) {
    return (
      <img
        src={iconUrl}
        alt={alt}
        className={cn('size-4 shrink-0 rounded-sm object-contain', className)}
        onError={() => setFailed(true)}
      />
    )
  }
  const Icon = resolvePluginIcon(icon)
  return <Icon className={className} />
}
