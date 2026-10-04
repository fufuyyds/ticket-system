import assert from 'node:assert/strict'
import {
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import test from 'node:test'

import {
  copySupportFiles,
  publishEntryFiles,
} from '../scripts/build-dashboard.mjs'

function write(path, content) {
  mkdirSync(join(path, '..'), { recursive: true })
  writeFileSync(path, content)
}

test('构建发布先复制带哈希的资源，期间旧入口始终可用，最后才切换入口', () => {
  const root = mkdtempSync(join(tmpdir(), 'dashboard-build-'))
  const stage = join(root, 'stage')
  const live = join(root, 'dist')
  try {
    write(join(live, 'admin/index.html'), '<script src="old.js"></script>')
    write(join(live, 'admin/assets/old.js'), 'old')
    write(join(stage, 'admin/index.html'), '<script src="new.js"></script>')
    write(join(stage, 'admin/assets/new.js'), 'new')
    write(join(stage, 'admin/favicon.svg'), '<svg>new</svg>')

    copySupportFiles(stage, live)

    assert.equal(readFileSync(join(live, 'admin/index.html'), 'utf8'), '<script src="old.js"></script>')
    assert.equal(readFileSync(join(live, 'admin/assets/new.js'), 'utf8'), 'new')

    publishEntryFiles(stage, live)
    assert.equal(readFileSync(join(live, 'admin/index.html'), 'utf8'), '<script src="new.js"></script>')
  } finally {
    rmSync(root, { recursive: true, force: true })
  }
})
