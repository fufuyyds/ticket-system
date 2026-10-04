import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

function source(path) {
  return readFileSync(resolve(import.meta.dirname, path), 'utf8')
}

const passwordControls = [
  {
    name: 'CPP 用户端',
    component: source('../src/cpp.css'),
    rule: /\.password-field input::-ms-reveal,\s*\.password-field input::-ms-clear\s*{\s*display:\s*none/,
  },
  {
    name: 'CPP 管理端账号登录',
    component: source('../src/components/CppAdminPage.vue'),
    rule: /\.cpp-password-input input::-ms-reveal,\s*\.cpp-password-input input::-ms-clear\s*{\s*display:\s*none/,
  },
  {
    name: '系统管理端登录',
    component: source('../src/components/AdminAuthPage.vue'),
    rule: /\.input-shell input::-ms-reveal,\s*\.input-shell input::-ms-clear\s*{\s*display:\s*none/,
  },
]

for (const control of passwordControls) {
  test(`${control.name}有自定义密码显示按钮时隐藏浏览器原生图标`, () => {
    assert.match(control.component, control.rule)
  })
}
