import { MoonIcon, SunIcon } from 'lucide-react'
import { useTheme } from 'next-themes'
import { Button } from '@/components/ui/button'
import { runViewTransition } from '@/lib/view-transition'

export function ThemeToggle() {
  const { resolvedTheme, setTheme } = useTheme()
  const isDark = resolvedTheme === 'dark'

  const handleToggle = (e: React.MouseEvent<HTMLButtonElement>) => {
    const rect = e.currentTarget.getBoundingClientRect()
    const x = rect.left + rect.width / 2
    const y = rect.top + rect.height / 2
    const maxRadius = Math.hypot(
      Math.max(x, window.innerWidth - x),
      Math.max(y, window.innerHeight - y),
    )
    const rootStyle = document.documentElement.style
    rootStyle.setProperty('--vt-x', `${x}px`)
    rootStyle.setProperty('--vt-y', `${y}px`)
    rootStyle.setProperty('--vt-r', `${maxRadius}px`)

    const next = isDark ? 'light' : 'dark'
    runViewTransition(() => setTheme(next), {
      rootClass: 'kr-theme-transition',
    })
  }

  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label="切换主题"
      onClick={handleToggle}
      className="relative overflow-hidden"
    >
      <SunIcon
        className="transition-[transform,opacity] duration-200 ease-out"
        style={{
          opacity: isDark ? 1 : 0,
          transform: isDark ? 'scale(1) rotate(0deg)' : 'scale(0.5) rotate(-90deg)',
        }}
      />
      <MoonIcon
        className="absolute transition-[transform,opacity] duration-200 ease-out"
        style={{
          opacity: isDark ? 0 : 1,
          transform: isDark ? 'scale(0.5) rotate(90deg)' : 'scale(1) rotate(0deg)',
        }}
      />
    </Button>
  )
}
