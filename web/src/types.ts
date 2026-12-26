export interface UserDTO {
  id: string
  username: string
  email: string | null
  role: 'root' | 'admin' | 'user'
  status: string
  group_id: string | null
  group_name: string
  group_multiplier?: number
  token_count?: number
  active_token_count?: number
  quota_micro: number
  used_quota_micro: number
  created_at: string | null
}

export interface GroupDTO {
  id: string
  name: string
  description: string
  multiplier: number
  allowed_plugins: string[] | null
  allowed_models: string[] | null
  is_default: boolean
  member_count: number
  created_at: string | null
}

export interface GroupDetailDTO {
  group: GroupDTO
  members: Array<{
    id: string
    username: string
    email: string | null
    role: 'root' | 'admin' | 'user' | string
    status: string
    quota_micro: number
  }>
}

export interface AdminCatalogModelDTO {
  id: string
  display_name: string
  plugin_id: string
  plugin_name: string
  region: string
  context_window: number | null
  max_output_tokens: number | null
  supports_tools: boolean
  supports_reasoning: boolean
  supports_vision: boolean
  reasoning_efforts: string[]
  is_free_model: boolean
  description: string
  credit_multiplier?: number | null
  price_factor?: number | null
  source: 'live' | 'route' | string
}

export interface ModelSyncStatusDTO {
  enabled: boolean
  interval_minutes: number
  on_startup: boolean
  prune_stale: boolean
  last_sync_at: string | null
  last_trigger: string | null
  next_sync_at: string | null
  total_models: number
  per_plugin: Record<
    string,
    {
      count: number
      status: string
      added: number
      removed: number
      error: string | null
      synced_at: string | null
    }
  >
}

export interface WallpaperItemDTO {
  id: string
  url: string
  label: string
  builtin?: boolean
}

export interface AuthWallpapersConfig {
  items: WallpaperItemDTO[]
  rotation_enabled: boolean
  interval_seconds: number
  order: 'sequential' | 'random'
  blur_strength: number
}

export interface BootstrapInfo {
  initialized: boolean
  allow_registration: boolean
  site_name: string
  site_subtitle: string
  auth_wallpapers?: AuthWallpapersConfig
}

export interface FieldHint {
  name: string
  label: string
  description?: string
  input_type: 'text' | 'password' | 'number' | 'boolean' | 'select' | 'textarea' | 'tags' | 'time' | 'cron' | 'json'
  required?: boolean
  default?: unknown
  placeholder?: string
  options?: { label: string; value: string }[]
  min_value?: number
  max_value?: number
  group?: string
}

export interface AuthFlowSpec {
  id: string
  label: string
  description?: string
  kind: 'device_poll' | 'loopback_callback' | 'form' | 'file_upload'
  fields: FieldHint[]
  supports_manual_callback?: boolean
  supports_reauth?: boolean
  regions: string[]
  accept?: string
}

export interface AccountActionSpec {
  id: string
  label: string
  description?: string
  variant: 'default' | 'secondary' | 'outline' | 'destructive'
  confirm_message?: string | null
  supports_single: boolean
  supports_batch: boolean
  region_filter?: string | null
  icon?: string
  hidden?: boolean
  input_fields?: FieldHint[]
  submit_label?: string
}

export interface ActionFollowUpOption {
  value: string
  label: string
  description?: string
  disabled?: boolean
  badge?: string | null
}

export interface ActionFollowUp {
  kind: 'multi_select' | 'form' | 'copy_text'
  title: string
  description?: string
  submit_action_id?: string | null
  submit_label?: string
  submit_field?: string
  select_all_label?: string
  empty_title?: string
  empty_description?: string
  options?: ActionFollowUpOption[]
  fields?: FieldHint[]
  copy_text?: string
}

export interface ActionResultDTO {
  ok: boolean
  message: string
  status?: string
  data?: Record<string, unknown>
  refresh_models?: boolean
  refresh_pool?: boolean
  follow_up?: ActionFollowUp | null
}

export interface SettingsSectionSpec {
  id: string
  title: string
  description?: string
  fields: FieldHint[]
}

export interface BuiltinColumnSpec {
  key: string
  label: string
  format: 'text' | 'mono' | 'badge' | 'number' | 'datetime' | 'boolean'
  align: 'left' | 'right'
  empty_text: string
}

export interface BuiltinStatSpec {
  id: string
  label: string
  value: string
  description: string
  badge?: string | null
}

export interface BuiltinPageSpec {
  id: string
  label: string
  title: string
  description: string
  icon: string
  kind: 'accounts' | 'dashboard'
  show_in_sidebar: boolean
  sidebar_order: number
  show_health_card: boolean
  show_region_filter: boolean
  show_jobs_card: boolean
  columns: BuiltinColumnSpec[]
  inline_actions: string[]
  toolbar_actions: string[]
  banner: string
}

export interface BuiltinPagePayload {
  stats: BuiltinStatSpec[]
  alerts: Array<{ title?: string; message: string; variant?: 'default' | 'destructive' | string }>
  sections: DetailSection[]
  row_extras: Record<string, Record<string, unknown>>
}

export interface PluginNavItemDTO {
  plugin_id: string
  plugin_name: string
  page_id: string
  label: string
  title: string
  description: string
  icon: string
  page_icon?: string
  icon_url?: string | null
  has_icon_image?: boolean
  kind: 'accounts' | 'dashboard'
  path: string
  sidebar_order: number
  account_count: number
  reauth_count: number
}

export interface PluginBuiltinPageResponse {
  plugin: PluginDTO & {
    icon?: string
    icon_url?: string | null
    has_icon_image?: boolean
  }
  page: BuiltinPageSpec
  payload: BuiltinPagePayload
  accounts: AccountDTO[]
  summary: {
    total: number
    healthy: number
    reauth_required: number
    cooling: number
    disabled: number
  }
}

export interface PluginUISchema {
  auth_flows: AuthFlowSpec[]
  account_actions: AccountActionSpec[]
  settings_sections: SettingsSectionSpec[]
  import_formats: AuthFlowSpec[]
  supports_export: boolean
  builtin_pages?: BuiltinPageSpec[]
}

export interface PluginDTO {
  id: string
  name: string
  version: string
  source: 'builtin' | 'uploaded'
  prev_version: string | null
  has_rollback: boolean
  sha256: string | null
  enabled: boolean
  status: string
  error_message: string | null
  in_flight: number
  icon?: string
  icon_url?: string | null
  has_icon_image?: boolean
  homepage?: string
  dependencies?: string[]
  missing_deps?: string[]
  needs_deps_install?: boolean
  has_readme?: boolean
  manifest: Record<string, unknown> & {
    description?: string
    author?: string
    homepage?: string
    capabilities?: string[]
    regions?: string[]
    dependencies?: string[]
    icon?: string
  }
  ui_schema: PluginUISchema | null
  config_schema: Record<string, unknown> | null
  account_count: number
  jobs: Array<{
    full_id: string
    label: string
    trigger: string
    cron?: string
    enabled: boolean
    last_run_at?: string | null
    next_run_at?: string | null
    last_error?: string | null
  }>
}

export interface AccountDTO {
  id: string
  plugin_id: string
  external_uid: string | null
  region: string
  alias: string
  kind: string
  device_id: string | null
  email: string | null
  status: string
  enabled: boolean
  manual_disabled: boolean
  manual_until: string | null
  manual_reason: string | null
  reauth_required: boolean
  auth_error_code: string | null
  cred_generation: number
  concurrency_limit: number
  effective_concurrency_limit?: number
  active_requests: number
  checkin_enabled: boolean
  cooldown_remaining: number
  credits_remaining: number | null
  last_checkin: string | null
  last_checkin_at: string | null
  last_error: string | null
  state: Record<string, unknown>
  extras?: Record<string, unknown>
}

export interface DetailSection {
  id: string
  title: string
  kind: 'kv_grid' | 'progress_bars' | 'badge_list' | 'table' | 'alert'
  data: unknown
}

export interface TokenDTO {
  id: string
  user_id: string
  owner_username?: string | null
  owner_group_id?: string | null
  group_id: string | null
  group_name: string | null
  group_multiplier: number | null
  effective_group_id: string | null
  effective_group_name: string
  effective_group_multiplier: number
  inherits_user_group: boolean
  name: string
  key_prefix: string
  status: string
  is_expired?: boolean
  is_exhausted?: boolean
  quota_limit_micro: number | null
  used_quota_micro: number
  allowed_models: string[] | null
  allowed_ips: string[] | null
  rpm_limit: number | null
  allow_pinned_account: boolean
  expires_at: string | null
  last_used_at: string | null
  created_at: string | null
}

export interface TokenOptionsDTO {
  can_select_any_group: boolean
  user_group_id: string | null
  groups: Array<{
    id: string
    name: string
    description: string
    multiplier: number
    allowed_plugins: string[] | null
    allowed_models: string[] | null
    is_default: boolean
  }>
  models: Array<{
    id: string
    display_name: string
    plugin_id: string
    region: string
    is_free_model: boolean
  }>
  users: Array<{
    id: string
    username: string
    role: string
    group_id: string | null
    group_name: string
  }>
}

export interface ModelItem {
  id: string
  display_name: string
  plugin_id: string
  region: string
  context_window: number | null
  max_output_tokens: number | null
  supports_tools: boolean
  supports_reasoning: boolean
  supports_vision: boolean
  reasoning_efforts: string[]
  is_free_model: boolean
  pricing: Record<string, number>
  group_multiplier: number
  description: string
  credit_multiplier?: number | null
  price_factor?: number | null
  icon_key?: string | null
  icon_url?: string | null
}

export interface RequestLogDTO {
  id: number
  request_id: string
  created_at: string
  user_id: string | null
  token_id: string | null
  plugin_id: string | null
  account_id: string | null
  protocol: string
  public_model: string
  upstream_model: string
  status_code: number
  ttft_ms: number | null
  total_ms: number
  tps: number | null
  prompt_tokens: number
  cached_tokens: number
  cache_creation_tokens?: number
  completion_tokens: number
  reasoning_tokens: number
  cost_micro: number
  official_cost_rmb: number
  upstream_credits: number | null
  error_code: string | null
  error_message: string | null
  client_ip: string
}

export interface PluginLogSummaryDTO {
  plugin_id: string
  total: number
  errors: number
  last_at: string | null
}

export interface PluginLogDTO {
  id: number
  created_at: string | null
  plugin_id: string
  account_id: string | null
  action: string
  level: 'info' | 'warning' | 'error' | string
  status: 'ok' | 'error' | string
  message: string
  detail: Record<string, unknown>
}

export interface TaskDTO {
  id: string
  kind: string
  plugin_id: string
  title: string
  status: 'running' | 'completed' | 'failed'
  total: number
  done: number
  succeeded: number
  failed: number
  results: Array<{ account_id: string; alias: string; ok: boolean; message: string }>
  error: string | null
}

export interface InstanceApiKeyDTO {
  id: string
  name: string
  key_prefix: string
  status: 'active' | 'revoked' | 'expired' | string
  expires_at: string | null
  last_used_at: string | null
  revoked_at: string | null
  created_at: string | null
}

export interface RemoteInstanceDTO {
  id: string
  name: string
  base_url: string
  api_key_prefix: string
  status: 'unknown' | 'online' | 'offline' | 'auth_failed' | string
  last_checked_at: string | null
  last_error: string | null
  remote_name: string | null
  remote_version: string | null
  created_at: string | null
  updated_at: string | null
}

export interface LocalInstanceDTO {
  id: 'local' | string
  name: string
  status: string
}
