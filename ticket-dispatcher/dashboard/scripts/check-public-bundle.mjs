import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { dirname, join, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const dashboardRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const distRoot = process.env.DASHBOARD_DIST_ROOT || join(dashboardRoot, 'dist')
const publicRoot = join(distRoot, 'public')
const adminRoot = join(distRoot, 'admin')
const forbidden = [
  '/ticket-fufu',
  '/auth/login',
  '/auth/admin',
  '/management',
  '__Host-td_admin',
  'ticket-dispatcher',
]

function walkFiles(root) {
  return readdirSync(root, { withFileTypes: true }).flatMap(entry => {
    const path = join(root, entry.name)
    return entry.isDirectory() ? walkFiles(path) : [path]
  })
}

if (!existsSync(join(publicRoot, 'public.html'))) {
  throw new Error('公共构建缺少 dist/public/public.html')
}
if (process.env.DASHBOARD_REQUIRE_ADMIN !== '0' && !existsSync(join(adminRoot, 'index.html'))) {
  throw new Error('管理构建缺少 dist/admin/index.html')
}
if (existsSync(join(distRoot, 'assets'))) {
  throw new Error('检测到共享 dist/assets 目录，公共端与管理端未物理隔离')
}

const publicFiles = walkFiles(publicRoot)
for (const file of publicFiles) {
  const content = readFileSync(file, 'utf8')
  for (const marker of forbidden) {
    if (content.includes(marker)) {
      throw new Error(`公共构建泄露管理端标记：${marker}（${relative(publicRoot, file)}）`)
    }
  }
}

console.log(`公共构建隔离检查通过（检查 ${publicFiles.length} 个文件）`)
