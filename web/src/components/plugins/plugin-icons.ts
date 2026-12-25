import {
  ActivityIcon,
  BotIcon,
  CatIcon,
  Code2Icon,
  CoinsIcon,
  CpuIcon,
  GlobeIcon,
  KeyRoundIcon,
  LayersIcon,
  PlugZapIcon,
  ShieldIcon,
  SparklesIcon,
  TerminalIcon,
  UsersIcon,
  ZapIcon,
  type LucideIcon,
} from 'lucide-react'

const ICON_MAP: Record<string, LucideIcon> = {
  activity: ActivityIcon,
  bot: BotIcon,
  cat: CatIcon,
  code: Code2Icon,
  coins: CoinsIcon,
  cpu: CpuIcon,
  globe: GlobeIcon,
  key: KeyRoundIcon,
  layers: LayersIcon,
  plug: PlugZapIcon,
  shield: ShieldIcon,
  sparkles: SparklesIcon,
  terminal: TerminalIcon,
  users: UsersIcon,
  zap: ZapIcon,
}

export function resolvePluginIcon(name?: string | null): LucideIcon {
  if (!name) return LayersIcon
  return ICON_MAP[name.trim().toLowerCase()] ?? LayersIcon
}
