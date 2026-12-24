import assert from 'node:assert/strict'
import { test } from 'node:test'
import { presetSettings, readCloudPresets, writeCloudPresets } from '../src/cloudConfigPresets.js'

test('配置预设独立保存表单参数，不保存密钥', () => {
  const data = new Map()
  const storage = { getItem: key => data.get(key), setItem: (key, value) => data.set(key, value) }
  const shanghai = { name: '上海', settings: { region_id: 'cn-shanghai', image_id: '', system_disk_size: 20, access_key_secret: 'fixture-secret' } }
  const hangzhou = { name: '杭州', settings: { region_id: 'cn-hangzhou', image_id: 'image-fixture' } }
  writeCloudPresets(storage, 'admin-a:account-a', [shanghai, hangzhou])
  assert.deepEqual(readCloudPresets(storage, 'admin-a:account-a'), [
    { name: '上海', settings: { region_id: 'cn-shanghai', image_id: '', system_disk_size: 20 } },
    hangzhou,
  ])
  assert.deepEqual(readCloudPresets(storage, 'admin-a:account-b'), [])
  assert.deepEqual(readCloudPresets(storage, 'admin-b:account-a'), [])
  assert.equal(data.get('admin-a:account-a').includes('fixture-secret'), false)
  assert.deepEqual(presetSettings({ access_key_id: 'fixture', key_pair_name: 'key-name' }), { key_pair_name: 'key-name' })
})

test('浏览器中损坏的预设数据可正常降级', () => {
  assert.deepEqual(readCloudPresets({ getItem: () => 'invalid' }, 'key'), [])
  assert.deepEqual(readCloudPresets({ getItem: () => '[null, {}]' }, 'key'), [])
})
