// 预设仅保存表单中的非密钥参数，按当前管理账号及云账号隔离。
const fields = [
  'region_id', 'zone_id', 'instance_type', 'v_switch_id', 'security_group_id',
  'image_id', 'system_disk_category', 'system_disk_size', 'internet_bandwidth_out',
  'spot_strategy', 'key_pair_name', 'biliticket_image_id', 'cppticket_image_id',
]

export function presetSettings(settings = {}) {
  return Object.fromEntries(fields.flatMap(field => {
    const value = settings[field]
    return typeof value === 'string' || (typeof value === 'number' && Number.isFinite(value))
      ? [[field, value]] : []
  }))
}

export function readCloudPresets(storage, key) {
  if (!key) return []
  try {
    const rows = JSON.parse(storage.getItem(key) || '[]')
    return Array.isArray(rows) ? rows.filter(row => typeof row?.name === 'string' && row.name.trim())
      .map(row => ({ name: row.name, settings: presetSettings(row.settings || {}) })) : []
  } catch {
    return []
  }
}

export function writeCloudPresets(storage, key, presets) {
  storage.setItem(key, JSON.stringify(presets.map(row => ({
    name: row.name, settings: presetSettings(row.settings),
  }))))
}
