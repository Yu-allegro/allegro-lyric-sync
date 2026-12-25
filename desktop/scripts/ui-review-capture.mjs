#!/usr/bin/env node
/**
 * Zero-dependency Desktop UI Review capture & layout audit script (Node 22+ / CDP).
 * Shared by Antigravity and Codex to capture real screenshots and measure Fluent 2 + Carbon
 * layout alignment, control height uniformity, overflow, and timeline vertical budget.
 */
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import net from 'node:net'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const desktopDir = path.resolve(__dirname, '..')
const repoRoot = path.resolve(desktopDir, '..')

function parseArgs(argv) {
  const args = {
    view: 'edit',
    out: path.join(repoRoot, 'tmp', 'ui-review'),
    viewports: [
      { width: 1024, height: 700 },
      { width: 1280, height: 800 },
      { width: 1440, height: 900 },
    ],
    modes: ['glass', 'light'],
    url: '',
    clicks: [],
    tag: '',
  }
  for (let i = 2; i < argv.length; i++) {
    const k = argv[i]
    const v = argv[i + 1]
    if (k === '--view' && v) {
      args.view = v
      i++
    } else if (k === '--out' && v) {
      args.out = path.resolve(v)
      i++
    } else if (k === '--url' && v) {
      args.url = v
      i++
    } else if (k === '--click' && v) {
      args.clicks.push(v)
      i++
    } else if (k === '--tag' && v) {
      args.tag = v
      i++
    } else if (k === '--modes' && v) {
      args.modes = v.split(',').map(s => s.trim()).filter(Boolean)
      i++
    } else if (k === '--viewports' && v) {
      args.viewports = v.split(',').map(pair => {
        const [w, h] = pair.trim().split('x').map(Number)
        return { width: w || 1280, height: h || 800 }
      })
      i++
    }
  }
  return args
}

function getFreePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer()
    srv.unref()
    srv.on('error', reject)
    srv.listen(0, '127.0.0.1', () => {
      const addr = srv.address()
      const port = typeof addr === 'object' && addr ? addr.port : 0
      srv.close(() => resolve(port))
    })
  })
}

function findBrowser() {
  const candidates = [
    process.env.UI_REVIEW_BROWSER,
    'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
    'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
    'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
  ].filter(Boolean)
  for (const p of candidates) {
    if (fs.existsSync(p)) return p
  }
  throw new Error('未找到 Chrome 或 Edge 浏览器，请设置环境变量 UI_REVIEW_BROWSER')
}

async function waitForHttp(url, timeoutMs = 20000) {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    try {
      const res = await fetch(url)
      if (res.ok) return true
    } catch {
      // retry
    }
    await new Promise(r => setTimeout(r, 200))
  }
  throw new Error(`等待服务就绪超时: ${url}`)
}

class CdpClient {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl)
    this.seq = 1
    this.pending = new Map()
    this.ready = new Promise((resolve, reject) => {
      this.ws.addEventListener('open', resolve)
      this.ws.addEventListener('error', reject)
    })
    this.events = []
    this.loadResolvers = []
    this.ws.addEventListener('message', ev => {
      const msg = JSON.parse(String(ev.data))
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id)
        this.pending.delete(msg.id)
        if (msg.error) reject(new Error(msg.error.message || JSON.stringify(msg.error)))
        else resolve(msg.result)
      } else if (msg.method === 'Page.loadEventFired') {
        const list = this.loadResolvers.splice(0)
        for (const fn of list) fn()
      } else if (msg.method === 'Runtime.exceptionThrown') {
        const d = msg.params?.exceptionDetails
        this.events.push(`${d?.text || 'Exception'}: ${d?.exception?.description || ''}`)
      }
    })
  }
  waitForLoad(timeoutMs = 15000) {
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('Timed out waiting for Page.loadEventFired')), timeoutMs)
      this.loadResolvers.push(() => {
        clearTimeout(timer)
        resolve()
      })
    })
  }
  async send(method, params = {}, timeoutMs = 15000) {
    await this.ready
    const id = this.seq++
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id)
        reject(new Error(`CDP timeout on ${method}`))
      }, timeoutMs)
      this.pending.set(id, {
        resolve: v => {
          clearTimeout(timer)
          resolve(v)
        },
        reject: e => {
          clearTimeout(timer)
          reject(e)
        },
      })
      this.ws.send(JSON.stringify({ id, method, params }))
    })
  }
  close() {
    try {
      this.ws.close()
    } catch {
      // ignore
    }
  }
}

const AUDIT_EXPRESSION = `(() => {
  const round = n => Math.round(n * 10) / 10
  const rectOf = sel => {
    const el = document.querySelector(sel)
    if (!el) return null
    const r = el.getBoundingClientRect()
    return { top: round(r.top), bottom: round(r.bottom), left: round(r.left), right: round(r.right), width: round(r.width), height: round(r.height) }
  }

  function inspectControlBar(rootSel) {
    const root = document.querySelector(rootSel)
    if (!root) return null
    const controls = Array.from(root.querySelectorAll('button, select, input[type="text"]')).filter(el => {
      const r = el.getBoundingClientRect()
      const cs = getComputedStyle(el)
      return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none'
    })
    const rows = []
    for (const el of controls) {
      const r = el.getBoundingClientRect()
      const cy = r.top + r.height / 2
      let row = rows.find(rw => Math.abs(rw.centerY - cy) <= 10)
      if (!row) {
        row = { centerY: cy, items: [] }
        rows.push(row)
      }
      row.items.push({
        tag: el.tagName.toLowerCase(),
        text: (el.textContent || el.getAttribute('aria-label') || '').trim().replace(/\\s+/g, ' ').slice(0, 24),
        height: round(r.height),
        centerY: round(cy),
        clipped: el.scrollWidth > el.clientWidth + 2,
      })
    }
    const heights = controls.map(el => round(el.getBoundingClientRect().height))
    const distinctHeights = [...new Set(heights)].sort((a, b) => a - b)
    const maxRowCenterDrift = rows.reduce((mx, rw) => {
      const ys = rw.items.map(it => it.centerY)
      return Math.max(mx, round(Math.max(...ys) - Math.min(...ys)))
    }, 0)
    const clippedItems = rows.flatMap(rw => rw.items.filter(it => it.clipped))
    return {
      controlCount: controls.length,
      rowCount: rows.length,
      minHeight: heights.length ? Math.min(...heights) : 0,
      maxHeight: heights.length ? Math.max(...heights) : 0,
      distinctHeights,
      maxRowCenterDrift,
      clippedCount: clippedItems.length,
      rows: rows.map(rw => ({
        count: rw.items.length,
        heights: [...new Set(rw.items.map(it => it.height))].sort((a, b) => a - b),
      })),
    }
  }

  const tableScroller = document.querySelector('section[aria-label="歌词四轨校对表"] .overflow-auto')
  const tableRows = Array.from(document.querySelectorAll('section[aria-label="歌词四轨校对表"] tbody tr'))
  const tableRect = tableScroller ? tableScroller.getBoundingClientRect() : null
  const theadEl = tableScroller?.querySelector('thead')
  const theadBottom = theadEl ? theadEl.getBoundingClientRect().bottom : (tableRect ? tableRect.top : 0)
  const visibleRowCount = tableRect
    ? tableRows.filter(tr => {
        const r = tr.getBoundingClientRect()
        return r.height > 0 && r.top >= theadBottom - 1 && r.bottom <= tableRect.bottom + 1
      }).length
    : 0
  const tableOverflowX = tableScroller ? round(tableScroller.scrollWidth - tableScroller.clientWidth) : 0

  return {
    viewport: { width: window.innerWidth, height: window.innerHeight },
    perfMode: document.body.classList.contains('perf-mode'),
    overflowX: round(document.documentElement.scrollWidth - window.innerWidth),
    overflowY: round(document.documentElement.scrollHeight - window.innerHeight),
    sections: {
      header: rectOf('header.glass-dock'),
      main: rectOf('main'),
      waveform: rectOf('section[aria-label="波形与字幕时间轴"]'),
      table: rectOf('section[aria-label="歌词四轨校对表"]'),
      inspector: rectOf('aside[aria-label="当前行详情编辑"]'),
      wordTimeline: rectOf('section[aria-label="逐字校轴"]'),
      openDialog: rectOf('dialog[open]'),
      footer: rectOf('footer.glass-bar'),
    },
    tableScrollerHeight: tableRect ? round(tableRect.height) : null,
    tableVisibleRows: visibleRowCount,
    tableOverflowX,
    topToolbar: inspectControlBar('header.glass-dock'),
    waveformToolbar: inspectControlBar('section[aria-label="波形与字幕时间轴"] > div:first-of-type'),
    waveformRow2: inspectControlBar('section[aria-label="波形与字幕时间轴"] > div:nth-of-type(2)'),
    wordTools: inspectControlBar('section[aria-label="逐字校轴"] .tools'),
    tableToolbar: inspectControlBar('section[aria-label="歌词四轨校对表"] > div:first-of-type'),
    inspectorControls: inspectControlBar('aside[aria-label="当前行详情编辑"]'),
    dialogControls: inspectControlBar('dialog[open]'),
    mainOverflowX: (() => {
      const m = document.querySelector('main')
      return m ? round(m.scrollWidth - m.clientWidth) : 0
    })(),
    dialogOverflowX: (() => {
      const d = document.querySelector('dialog[open]')
      return d ? round(d.scrollWidth - d.clientWidth) : 0
    })(),
    dialogOverflowY: (() => {
      const d = document.querySelector('dialog[open]')
      return d ? round(d.scrollHeight - d.clientHeight) : 0
    })(),
  }
})()`

async function main() {
  const args = parseArgs(process.argv)
  fs.mkdirSync(args.out, { recursive: true })

  let viteProc = null
  let browserProc = null
  let userDataDir = ''
  let cdp = null
  let baseUrl = args.url

  try {
    if (!baseUrl) {
      const vitePort = await getFreePort()
      baseUrl = `http://127.0.0.1:${vitePort}`
      const viteBin = path.join(desktopDir, 'node_modules', 'vite', 'bin', 'vite.js')
      viteProc = spawn(process.execPath, [viteBin, '--host', '127.0.0.1', '--port', String(vitePort), '--strictPort'], {
        cwd: desktopDir,
        stdio: ['ignore', 'pipe', 'pipe'],
      })
      viteProc.stderr.on('data', chunk => {
        const s = String(chunk).trim()
        if (s) console.error('[vite]', s)
      })
      await waitForHttp(baseUrl, 25000)
    }

    const cdpPort = await getFreePort()
    const browserBin = findBrowser()
    userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'allegro-ui-review-'))
    browserProc = spawn(
      browserBin,
      [
        '--headless=new',
        `--remote-debugging-port=${cdpPort}`,
        `--user-data-dir=${userDataDir}`,
        '--no-first-run',
        '--no-default-browser-check',
        '--disable-background-networking',
        '--window-size=1440,900',
        'about:blank',
      ],
      { stdio: ['ignore', 'ignore', 'ignore'] },
    )

    await waitForHttp(`http://127.0.0.1:${cdpPort}/json/version`, 15000)
    const targets = await (await fetch(`http://127.0.0.1:${cdpPort}/json/list`)).json()
    const pageTarget = targets.find(t => t.type === 'page' && t.webSocketDebuggerUrl)
    if (!pageTarget) throw new Error('未找到可用的浏览器页面 Target')

    cdp = new CdpClient(pageTarget.webSocketDebuggerUrl)
    await cdp.send('Page.enable')
    await cdp.send('Runtime.enable')

    const report = []

    for (const mode of args.modes) {
      const lightFlag = mode === 'light' ? '1' : '0'
      const targetUrl = `${baseUrl}/?ui_preview=${encodeURIComponent(args.view)}&light=${lightFlag}`

      for (const vp of args.viewports) {
        await cdp.send('Emulation.setDeviceMetricsOverride', {
          width: vp.width,
          height: vp.height,
          deviceScaleFactor: 1,
          mobile: false,
        })
        const loadPromise = cdp.waitForLoad(15000)
        await cdp.send('Page.navigate', { url: targetUrl })
        await loadPromise
        const waitReadyExpr = `new Promise((resolve, reject) => {
          const deadline = Date.now() + 10000
          const check = () => {
            if (document.querySelector('header')) return resolve(true)
            if (Date.now() > deadline) return reject(new Error('Timed out waiting for <header>'))
            setTimeout(check, 80)
          }
          check()
        })`
        const waitRes = await cdp.send('Runtime.evaluate', { expression: waitReadyExpr, awaitPromise: true }, 12000)
        if (waitRes?.exceptionDetails) {
          const docHtml = await cdp.send('Runtime.evaluate', { expression: 'document.documentElement.outerHTML.slice(0, 500)', returnByValue: true })
          console.error('Wait failed:', waitRes.exceptionDetails.exception?.description || waitRes.exceptionDetails.text)
          if (cdp.events.length) console.error('Page exceptions:', cdp.events.join('\n'))
          console.error('DOM:', docHtml?.result?.value)
          throw new Error('App failed to mount <header>')
        }
        await cdp.send('Runtime.evaluate', {
          expression: 'document.fonts.ready.then(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))))',
          awaitPromise: true,
        })
        await new Promise(r => setTimeout(r, 250))

        for (const clickSpec of args.clicks) {
          const clickExpr = `(() => {
            const spec = ${JSON.stringify(clickSpec)}
            let el = null
            if (spec.startsWith('css:')) {
              el = document.querySelector(spec.slice(4))
            } else {
              el = Array.from(document.querySelectorAll('button')).find(b => (b.textContent || '').includes(spec) || (b.getAttribute('aria-label') || '').includes(spec))
            }
            if (!el) return 'not-found:' + spec
            el.click()
            return 'clicked:' + spec
          })()`
          const clickRes = await cdp.send('Runtime.evaluate', { expression: clickExpr, returnByValue: true })
          if (String(clickRes?.result?.value || '').startsWith('not-found:')) {
            throw new Error(`Dialog trigger not found: ${clickSpec}`)
          }
          await new Promise(r => setTimeout(r, 420))
        }

        const evalRes = await cdp.send('Runtime.evaluate', {
          expression: AUDIT_EXPRESSION,
          returnByValue: true,
        })
        const metrics = evalRes?.result?.value ?? {}

        const shotRes = await cdp.send('Page.captureScreenshot', { format: 'png' })
        const prefix = args.tag ? `${args.view}-${args.tag}` : args.view
        const fileName = `${prefix}-${mode}-${vp.width}x${vp.height}.png`
        const filePath = path.join(args.out, fileName)
        fs.writeFileSync(filePath, Buffer.from(shotRes.data, 'base64'))

        report.push({ file: fileName, mode, viewport: `${vp.width}x${vp.height}`, metrics })
      }
    }

    const reportPath = path.join(args.out, `${args.view}-report.json`)
    fs.writeFileSync(reportPath, JSON.stringify(report, null, 2), 'utf8')

    console.log(`UI Review capture complete -> ${args.out}`)
    for (const item of report) {
      const m = item.metrics
      const hdrH = m.sections?.header?.height ?? '-'
      const wfH = m.sections?.waveform?.height ?? '-'
      const tblH = m.sections?.table?.height ?? '-'
      const insH = m.sections?.inspector?.height ?? '-'
      const ftH = m.sections?.footer?.height ?? '-'
      const tbHeights = m.topToolbar?.distinctHeights?.join(',') ?? '-'
      const wfHeights = m.waveformToolbar?.distinctHeights?.join(',') ?? '-'
      const wf2Rows = m.waveformRow2?.rowCount ?? '-'
      const dlgInfo = m.sections?.openDialog
        ? ` dlg(${m.sections.openDialog.width}x${m.sections.openDialog.height} ovX:${m.dialogOverflowX} ovY:${m.dialogOverflowY} h:[${m.dialogControls?.distinctHeights?.join(',') ?? '-'}])`
        : ''
      const wordInfo = m.wordTools
        ? ` wordTools(rows:${m.wordTools.rowCount} h:[${m.wordTools.distinctHeights.join(',')}] drift:${m.wordTools.maxRowCenterDrift})`
        : ''
      console.log(
        `[${item.mode} ${item.viewport}] overflow=(x:${m.overflowX}, y:${m.overflowY}, mainX:${m.mainOverflowX}, tblX:${m.tableOverflowX}) ` +
        `heights(hdr:${hdrH} wf:${wfH} tbl:${tblH}[fullRows:${m.tableVisibleRows}] ins:${insH} ft:${ftH}) ` +
        `topBar(rows:${m.topToolbar?.rowCount} h:[${tbHeights}] drift:${m.topToolbar?.maxRowCenterDrift}) ` +
        `waveBar(r1:${m.waveformToolbar?.rowCount} r2:${wf2Rows} h1:[${wfHeights}] drift:${m.waveformToolbar?.maxRowCenterDrift})` +
        wordInfo + dlgInfo
      )
    }
  } finally {
    cdp?.close()
    try {
      browserProc?.kill()
    } catch {
      // ignore
    }
    try {
      viteProc?.kill()
    } catch {
      // ignore
    }
    if (userDataDir) {
      setTimeout(() => {
        try {
          fs.rmSync(userDataDir, { recursive: true, force: true })
        } catch {
          // ignore
        }
      }, 300)
    }
  }
}

main().catch(err => {
  console.error(err)
  process.exit(1)
})
