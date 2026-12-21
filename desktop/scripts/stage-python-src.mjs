import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const desktopDir = path.resolve(__dirname, '..')
const repoRoot = path.resolve(desktopDir, '..')
const srcPkg = path.join(repoRoot, 'allegro_lyric_sync')
const stageRoot = path.join(desktopDir, 'src-tauri', 'resources', 'py-runtime')
const dstPkg = path.join(stageRoot, 'allegro_lyric_sync')

const EXCLUDED_DIRS = new Set(['_vendor', '__pycache__', '.pytest_cache', '.mypy_cache', '.ruff_cache'])
const EXCLUDED_FILES = new Set([
  'gui.py',
  'ui_theme.py',
  'ui_widgets.py',
  'dragdrop.py',
  'timeline_view.py',
  'project_actions.py',
  'project_view.py',
])
const EXCLUDED_EXTS = new Set(['.pyc', '.pyo'])

let fileCount = 0
let totalBytes = 0

function copyFiltered(srcDir, dstDir) {
  fs.mkdirSync(dstDir, { recursive: true })
  for (const entry of fs.readdirSync(srcDir, { withFileTypes: true })) {
    if (entry.isDirectory()) {
      if (EXCLUDED_DIRS.has(entry.name)) continue
      copyFiltered(path.join(srcDir, entry.name), path.join(dstDir, entry.name))
      continue
    }
    if (!entry.isFile()) continue
    if (srcDir === srcPkg && EXCLUDED_FILES.has(entry.name)) continue
    const ext = path.extname(entry.name).toLowerCase()
    if (EXCLUDED_EXTS.has(ext)) continue
    const srcFile = path.join(srcDir, entry.name)
    const dstFile = path.join(dstDir, entry.name)
    fs.copyFileSync(srcFile, dstFile)
    const st = fs.statSync(dstFile)
    fileCount += 1
    totalBytes += st.size
  }
}

if (!fs.existsSync(srcPkg)) {
  console.error(`Source package not found: ${srcPkg}`)
  process.exit(1)
}

fs.rmSync(stageRoot, { recursive: true, force: true })
copyFiltered(srcPkg, dstPkg)
console.log(
  `Staged ${fileCount} files (${(totalBytes / 1024).toFixed(1)} KB) into ${path.relative(desktopDir, dstPkg)}`,
)
