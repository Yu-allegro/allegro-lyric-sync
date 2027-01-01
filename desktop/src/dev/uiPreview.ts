import type { Pinia } from 'pinia'
import { useProjectStore } from '../stores/project'
import type { LyricProject, Segment, WaveformPayload } from '../types/project'

function buildSyntheticPeaks(count: number, vocal = false): number[] {
  const peaks: number[] = []
  for (let i = 0; i < count; i++) {
    const phase = i * (vocal ? 0.23 : 0.17)
    const env = 0.5 + 0.45 * Math.sin(i * 0.045)
    const detail = Math.abs(Math.sin(phase) * Math.cos(phase * 0.63))
    const val = Math.min(0.96, Math.max(0.06, env * (vocal ? 0.72 : 0.88) * (0.35 + 0.65 * detail)))
    peaks.push(Number(val.toFixed(3)))
  }
  return peaks
}

function buildDemoSegments(): Segment[] {
  const rows: Array<{ ja: string; romaji: string; start: number; end: number; confidence: number }> = [
    { ja: '夜空に溶ける桜色の声', romaji: 'yozora ni tokeru sakurairo no koe', start: 0.42, end: 3.18, confidence: 0.94 },
    { ja: '静かな拍動を確かめながら', romaji: 'shizuka na hakudou o tashikamenagara', start: 3.35, end: 6.42, confidence: 0.91 },
    { ja: '指先でなぞる光のメロディ', romaji: 'yubisaki de nazoru hikari no merodi', start: 6.58, end: 9.84, confidence: 0.89 },
    { ja: 'かすれた息まで聴き逃さないで', romaji: 'kasureta iki made kikinogasanaide', start: 10.12, end: 13.45, confidence: 0.19 },
    { ja: 'ガラスの向こうで揺れる残響', romaji: 'garasu no mukou de yureru zankyou', start: 13.68, end: 16.92, confidence: 0.86 },
    { ja: '一拍ごとに世界が色づく', romaji: 'ippaku goto ni sekai ga irozuku', start: 17.15, end: 20.48, confidence: 0.92 },
    { ja: '言葉の輪郭をそっと合わせて', romaji: 'kotoba no rinkaku o sotto awasete', start: 20.82, end: 24.16, confidence: 0.88 },
    { ja: '遠くのステージへ届くように', romaji: 'tooku no suteeji e todoku you ni', start: 24.42, end: 27.95, confidence: 0.93 },
    { ja: '途切れた記憶も繋ぎ直して', romaji: 'togireta kioku mo tsunaginaoshite', start: 28.32, end: 31.64, confidence: 0.84 },
    { ja: 'サビの入り口で息を吸い込む', romaji: 'sabi no iriguchi de iki o suikomu', start: 32.02, end: 35.48, confidence: 0.95 },
    { ja: '重ねた和音が胸を震わせる', romaji: 'kasaneta waon ga mune o furuwaseru', start: 35.72, end: 39.26, confidence: 0.9 },
    { ja: '最後の余韻まで丁寧に刻む', romaji: 'saigo no yoin made teinei ni kizamu', start: 39.55, end: 43.1, confidence: 0.96 },
  ]

  return rows.map((row, idx) => {
    const chars = Array.from(row.ja)
    const span = (row.end - row.start) / Math.max(1, chars.length)
    const words = chars.map((ch, wi) => ({
      word: ch,
      start: Number((row.start + wi * span).toFixed(3)),
      end: Number((row.start + (wi + 1) * span).toFixed(3)),
      confidence: idx === 3 ? 0.21 : 0.92,
    }))
    if (idx === 3) {
      words[4].end = Number((words[4].start + 0.030).toFixed(3))
      words[5].start = words[4].end
    }
    return {
      text: row.ja,
      start: row.start,
      end: row.end,
      confidence: row.confidence,
      words,
      pron: { romaji: row.romaji },
    }
  })
}

function buildDemoProject(segments: Segment[]): LyricProject {
  return {
    paths: {
      media: 'D:/Songs/sakura_nocturne_mix.wav',
      lyrics: 'D:/Songs/sakura_nocturne_ja.txt',
      romaji: '',
      zh: 'D:/Songs/sakura_nocturne_zh.txt',
      en: 'D:/Songs/sakura_nocturne_en.txt',
    },
    texts: {
      ja: segments.map(s => s.text),
      romaji: null,
      zh: [
        '融化在夜空中的樱粉色歌声',
        '一边确认着安静的节拍脉动',
        '用指尖描摹着光芒的旋律',
        '连沙哑的换气声也不要错过',
        '在玻璃另一侧轻轻摇曳的余响',
        '随着每一拍世界染上了色彩',
        '轻柔地校准每一句话的轮廓',
        '愿它能传达到远方的舞台',
        '把断续的记忆也重新串联起',
        '在副歌入口深吸一口气息',
        '重叠的和弦震动着心扉',
        '直到最后余韵都细细铭刻',
      ],
      en: [
        'Sakura-tinted voice melting into the night sky',
        'Tracing the quiet pulse with steady breath',
        'Drawing a melody of light with my fingertips',
        'Do not miss even the faintest whispered inhale',
        'Reverb trembling softly beyond the glass',
        'With every single beat the world gains color',
        'Aligning the contour of each lyric gently',
        'So it reaches the distant glowing stage',
        'Reconnecting every fragmented memory in time',
        'Drawing a breath at the chorus entrance',
        'Layered chords resonating through my chest',
        'Carving every beat down to the final echo',
      ],
    },
    tracks: '日罗中英',
    formats: ['srt', 'ass', 'lrc', 'json'],
    depth: 'heavy',
    outdir: 'D:/Songs/out',
    open_when_done: false,
    outcome: {
      segments,
      depth: 'heavy',
      engine: 'owsm+omniasr',
      alignment_text: '',
      quality_score: 0.91,
    },
    aligned_media: {},
    aligned_lyrics: '',
  }
}

export function applyUiPreviewFromLocation(pinia?: Pinia): void {
  const params = new URLSearchParams(window.location.search)
  const mode = params.get('ui_preview')
  if (!mode) return

  const simulatedRuntime = {
    modelPaths: {},
    pythonPath: 'D:\\Everyric2-master\\.venv\\Scripts\\python.exe',
    repoRoot: 'D:\\视频\\pjsk-lyric-sync',
    mmsStatus: 'ready',
    envFileExists: true,
    envFilePath: 'D:\\视频\\pjsk-lyric-sync\\.env',
    envOverride: '',
    bundledSource: false,
    ffmpegPath: 'ffmpeg',
    ready: true,
    notes: [],
    pythonOverride: '',
  }

  // Browser-only dev preview stub so Tauri asset URL & runtime helpers work outside WebView2.
  const win = window as unknown as Record<string, unknown>
  if (!win.__TAURI_INTERNALS__) {
    win.__TAURI_INTERNALS__ = {
      convertFileSrc: () => '',
      invoke: async (cmd: string) => {
        if (cmd === 'detect_runtime') return simulatedRuntime
        return null
      },
      transformCallback: () => 0,
    }
  }

  const store = useProjectStore(pinia)
  const lightParam = params.get('light')
  if (lightParam === '1' || lightParam === 'true') {
    store.lightMode = true
  } else if (lightParam === '0' || lightParam === 'false') {
    store.lightMode = false
  }

  store.runtime = simulatedRuntime

  if (mode === 'align') {
    store.activeTab = 'align'
    return
  }

  if (mode === 'empty') {
    store.project = null
    store.activeTab = 'edit'
    return
  }

  if (mode === 'edit' || mode === 'edit-word') {
    const segments = buildDemoSegments()
    const duration = 45
    const binSec = 0.05
    const peakCount = Math.ceil(duration / binSec)
    const vocals: WaveformPayload = {
      wavPath: 'D:/Songs/sakura_nocturne_vocals.wav',
      duration,
      binSec,
      peaks: buildSyntheticPeaks(peakCount, true),
    }
    store.filePath = 'D:/Songs/sakura_nocturne_luka.lyric.json'
    store.project = buildDemoProject(segments)
    store.mediaExists = true
    store.waveform = {
      wavPath: 'D:/Songs/sakura_nocturne_mix.wav',
      duration,
      binSec,
      peaks: buildSyntheticPeaks(peakCount, false),
      vocals,
    }
    store.audioSrc = 'data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEARKwAAIhYAQACABAAZGF0YQAAAAA='
    store.selectedIndices = [3]
    store.activeIndex = 3
    store.focusedWordIndex = 4
    store.playhead = mode === 'edit-word' ? segments[3].words![4].start : segments[3].start
    store.dirty = true
    store.wordMode = mode === 'edit-word'
    store.activeTab = 'edit'
    store.setStatus('预览模式：已载入 12 句四轨示例工程（含 1 句低置信行）', 'info')
  }
}
