import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  buildAccountActivityDirectory,
  formatAccountActivityTime,
} from '../src/accountActivityDirectory.js'

test('同一活动的不同开抢时间合并为一个账号分类', () => {
  const directory = buildAccountActivityDirectory({
    rows: [
      { account_id: 'bili_a', project_id: 100, label: '无畏契约季后赛', deadline: 1786068000, assign_body: { project_name: 'V26无畏巡回成都站 - 2026 VCT CN联赛第二赛段季后赛后五日' } },
      { account_id: 'bili_b', project_id: 100, label: '无畏契约季后赛', deadline: 1786082400, assign_body: { project_name: 'V26无畏巡回成都站 - 2026 VCT CN联赛第二赛段季后赛后五日' } },
      { account_id: 'bili_a', project_id: 100, label: '无畏契约季后赛', deadline: 1786082400, assign_body: { project_name: 'V26无畏巡回成都站 - 2026 VCT CN联赛第二赛段季后赛后五日' } },
    ],
    catalog: [{ project_id: 100, display_name: 'CPG08' }],
    accountIds: ['bili_a', 'bili_b', 'bili_c'],
  })

  assert.equal(directory.activities.length, 1)
  assert.equal(directory.activities[0].key, 'project:100')
  assert.equal(directory.activities[0].label, 'V26无畏巡回成都站 - 2026 VCT CN联赛第二赛段季后赛后五日')
  assert.equal(directory.activities[0].note, '2 次开抢 · 8/7 10:00、8/7 14:00')
  assert.deepEqual(directory.activities[0].saleTimestamps, [1786068000, 1786082400])
  assert.deepEqual(directory.activities[0].batches.map(batch => ({
    key: batch.key,
    label: batch.label,
    count: batch.count,
    accountIds: [...batch.accountIds],
  })), [
    {
      key: 'project:100:sale:1786082400',
      label: '8/7 14:00',
      count: 2,
      accountIds: ['bili_a', 'bili_b'],
    },
    {
      key: 'project:100:sale:1786068000',
      label: '8/7 10:00',
      count: 1,
      accountIds: ['bili_a'],
    },
  ])
  assert.equal(directory.accountActivityKeys.get('bili_a').size, 1)
  assert.equal(directory.unassignedCount, 1)
})

test('平台正式名称优先于票务目录别名和申请标签', () => {
  const directory = buildAccountActivityDirectory({
    rows: [{ account_id: 'bili_a', project_id: 200, project_name: '2026无畏契约冠军巡回赛成都站', label: '无畏契约季后赛', deadline: 1786292400 }],
    catalog: [{ project_id: 200, display_name: 'V26' }],
    accountIds: ['bili_a'],
  })

  assert.equal(directory.activities[0].label, '2026无畏契约冠军巡回赛成都站')
})

test('同批次的审计记录与当前任务不会重复计算账号', () => {
  const directory = buildAccountActivityDirectory({
    rows: [
      {
        account_id: 'bili_a',
        project_id: 1004605,
        project_name: '佛山·第八届COMICUP（湾区）创作交流展',
        label: 'CPG08',
        deadline: 1786273200,
      },
      {
        account_id: 'bili_a',
        project_id: 1004605,
        label: 'CPG08',
        deadline: '2026-08-09 19:00:00',
        assign_body: {
          project_id: 1004605,
          account_id: 'bili_a',
          project_name: '佛山·第八届COMICUP（湾区）创作交流展',
        },
      },
    ],
    catalog: [{ project_id: 1004605, display_name: 'CPG08' }],
    accountIds: ['bili_a'],
  })

  assert.equal(directory.activities.length, 1)
  assert.equal(directory.activities[0].count, 1)
  assert.equal(directory.activities[0].label, '佛山·第八届COMICUP（湾区）创作交流展')
  assert.equal(directory.activities[0].note, '8/9 19:00 开抢')
})

test('开抢时间固定按中国时区显示', () => {
  assert.equal(formatAccountActivityTime(1786082400), '8/7 14:00')
})

test('手动迁移后账号只归入指定目标活动', () => {
  const directory = buildAccountActivityDirectory({
    rows: [
      { account_id: 'bili_a', project_id: 100, project_name: '原活动', deadline: 1786068000 },
      { account_id: 'bili_b', project_id: 200, project_name: '目标活动', deadline: 1786082400 },
    ],
    accountIds: ['bili_a', 'bili_b'],
    activityOverrides: { bili_a: 200 },
  })

  assert.deepEqual(directory.activities.map(activity => [activity.key, [...activity.accountIds]]), [
    ['project:200', ['bili_a', 'bili_b']],
  ])
  assert.deepEqual(directory.activities[0].batches.map(batch => [
    batch.key,
    batch.label,
    [...batch.accountIds],
  ]), [
    ['project:200:sale:1786082400', '8/7 14:00', ['bili_b']],
    ['project:200:manual', '手动归类', ['bili_a']],
  ])
  assert.deepEqual([...directory.accountActivityKeys.get('bili_a')], ['project:200'])
})
