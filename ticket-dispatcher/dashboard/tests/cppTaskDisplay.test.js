import test from 'node:test'
import assert from 'node:assert/strict'

import {
  cppTaskAccountName,
  cppTaskBuyerText,
  cppTaskSaleTime,
  cppTaskTarget,
} from '../src/cppTaskDisplay.js'

const account = {
  account_id: 'cpp_demo',
  display_name: '漫展抢票号',
  phone: '15900006328',
  buyers: [
    { name: '黄琳', personal_id: '441621200805237325', tel: '15118992079' },
  ],
}

const task = {
  account_id: 'cpp_demo',
  phone: '15900006328',
  event_name: 'COMICUPG08',
  session_name: 'COMICUPG08',
  ticket_name: 'DAY1 VIP票',
  sale_time: '1786878000000',
  buyers: ['黄琳'],
  xianyu_order_id: '5127683617279003021',
}

test('CPP 任务卡使用昵称且不会回退显示手机号', () => {
  assert.equal(cppTaskAccountName(task, [account]), '漫展抢票号')
  assert.equal(cppTaskAccountName({ ...task, account_id: 'deleted' }, []), 'CPP 账号')
})

test('CPP 目标票务去除重复活动名称', () => {
  assert.equal(cppTaskTarget(task), 'COMICUPG08 · DAY1 VIP票')
})

test('CPP 毫秒开票时间统一为 B 站日期格式', () => {
  assert.equal(cppTaskSaleTime(task.sale_time), '2026-08-16 19:00:00')
})

test('CPP 购买人展示姓名、证件号和手机号', () => {
  assert.equal(cppTaskBuyerText(task, [account]), '黄琳 · 441621200805237325 · 15118992079')
})
