import {
  copyFileSync,
  existsSync,
  mkdirSync,
  readdirSync,
  renameSync,
  rmSync,
} from 'node:fs'
import { spawnSync } from 'node:child_process'
import { basename, dirname, join, resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const dashboardRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const liveRoot = join(dashboardRoot, 'dist')
const entryNames = new Set(['index.html', 'public.html', 'cpp.html', 'console-redesign.html'])
let temporaryFileSequence = 0

function walkFiles(root) {
  if (!existsSync(root)) return []
  return readdirSync(root, { withFileTypes: true }).flatMap(entry => {
    const path = join(root, entry.name)
    return entry.isDirectory() ? walkFiles(path) : [path]
  })
}

function atomicCopy(source, target) {
  mkdirSync(dirname(target), { recursive: true })
  temporaryFileSequence += 1
  const temporary = `${target}.tmp-${process.pid}-${temporaryFileSequence}`
  copyFileSync(source, temporary)
  renameSync(temporary, target)
}

function copySelectedFiles(stageRoot, destinationRoot, select) {
  for (const source of walkFiles(stageRoot)) {
    if (!select(source)) continue
    const relativePath = source.slice(stageRoot.length + 1)
    atomicCopy(source, join(destinationRoot, relativePath))
  }
}

/** 先发布带哈希的 JS/CSS 与图标，旧 HTML 在此期间仍可正常访问。 */
export function copySupportFiles(stageRoot, destinationRoot) {
  copySelectedFiles(stageRoot, destinationRoot, source => !entryNames.has(basename(source)))
}

/** 所有依赖资源就绪后，才以原子 rename 切换 SPA 入口。 */
export function publishEntryFiles(stageRoot, destinationRoot) {
  copySelectedFiles(stageRoot, destinationRoot, source => entryNames.has(basename(source)))
}

export function publishBuild(stageRoot, destinationRoot) {
  copySupportFiles(stageRoot, destinationRoot)
  publishEntryFiles(stageRoot, destinationRoot)
}

function run(command, args, env) {
  const result = spawnSync(command, args, {
    cwd: dashboardRoot,
    env,
    stdio: 'inherit',
  })
  if (result.error) throw result.error
  if (result.status !== 0) process.exit(result.status || 1)
}

function main() {
  const requestedTarget = process.argv[2]
  if (requestedTarget && !['admin', 'public', 'cpp'].includes(requestedTarget)) {
    throw new Error(`未知构建目标：${requestedTarget}`)
  }
  const targets = requestedTarget ? [requestedTarget] : ['admin', 'public', 'cpp']
  const stageRoot = join(dashboardRoot, `.dist-stage-${process.pid}`)
  const viteBin = join(dashboardRoot, 'node_modules/vite/bin/vite.js')
  const checkScript = join(dashboardRoot, 'scripts/check-public-bundle.mjs')
  const buildEnvironment = {
    ...process.env,
    DASHBOARD_DIST_ROOT: stageRoot,
  }

  rmSync(stageRoot, { recursive: true, force: true })
  try {
    for (const target of targets) {
      run(process.execPath, [viteBin, 'build', '--mode', target], buildEnvironment)
    }
    if (targets.includes('public')) {
      run(process.execPath, [checkScript], {
        ...buildEnvironment,
        DASHBOARD_REQUIRE_ADMIN: targets.includes('admin') ? '1' : '0',
      })
    }
    publishBuild(stageRoot, liveRoot)
    console.log('控制台构建已无中断发布，旧页面资源继续保留。')
  } finally {
    rmSync(stageRoot, { recursive: true, force: true })
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main()
}
