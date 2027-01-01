import type {
  DiagnosticFinding, DiagnosticKind, DiagnosticReport, DiagnosticSegmentInput, DiagnosticSeverity,
} from '../types/project'

export const LOW_CONFIDENCE_THRESHOLD = 0.25

// Match Rust's rounding at exact duration boundaries, including negative halves.
function round(n: number) {
  return Math.sign(n) * Math.round(Math.abs(n))
}

function ms(seconds: number) {
  return round(seconds * 1e9) / 1e6
}

export function analyzeTimingStructure(
  segments: DiagnosticSegmentInput[],
  options: Partial<Pick<DiagnosticReport, 'acousticStatus' | 'acousticNote'>> = {},
): DiagnosticReport {
  const findings: DiagnosticFinding[] = []
  segments.forEach((line, lineIndex) => {
    function check(start: number, end: number, previous?: number, wordIndex?: number) {
      const label = wordIndex === undefined ? '歌词行' : '字词'
      function add(kind: DiagnosticKind, severity: DiagnosticSeverity, title: string,
        detail: string, measuredMs?: number) {
        const id = `${lineIndex}:${wordIndex ?? 'line'}:${kind[0].toUpperCase()}${kind.slice(1)}`
        findings.push({ id, lineIndex, wordIndex, kind, severity, title, detail, measuredMs })
      }

      const duration = ms(end - start)
      const d = round(duration)
      if (end < start) {
        add('reversedBounds', 'error', `${label}时间倒置`, `结束时间比开始时间早 ${Math.abs(d)} 毫秒。`, d)
      } else if (duration <= 1) {
        add('collapsedDuration', 'error', `${label}时长不足`, `时长仅 ${d} 毫秒，请检查起止时间。`, d)
      } else if (wordIndex !== undefined) {
        if (duration < 45) {
          add('collapsedDuration', 'warning', '字词过短', `时长为 ${d} 毫秒，短于 45 毫秒。`, d)
        } else if (duration > 2600) {
          add('unusuallyLongWord', 'warning', '字词过长', `时长为 ${d} 毫秒，超过 2600 毫秒，请确认是否为长音。`, d)
        }
      }
      if (previous !== undefined && ms(previous - start) > 1) {
        const n = round(ms(previous - start))
        add('overlap', 'warning', `${label}重叠`, `与前一个${label}重叠 ${n} 毫秒。`, n)
      }
      if (wordIndex !== undefined) {
        const outside = ms(Math.max(line.start - start, end - line.end))
        if (outside > 2) {
          const n = round(outside)
          add('outsideLine', 'warning', '字词超出本行', `字词起止时间最多超出本行 ${n} 毫秒。`, n)
        }
      } else if (line.confidence != null && line.confidence < LOW_CONFIDENCE_THRESHOLD) {
        add('lowConfidence', 'warning', '本行置信度较低',
          `置信度为 ${line.confidence}，低于 ${LOW_CONFIDENCE_THRESHOLD}，请试听核对。`)
      }
    }
    check(line.start, line.end, segments[lineIndex - 1]?.end)
    line.words?.forEach((word, i, words) => check(word.start, word.end, words[i - 1]?.end, i))
  })

  const flaggedLineIndices = [...new Set(findings.map(f => f.lineIndex))]
  return {
    acousticStatus: options.acousticStatus ?? 'unavailableNoAudio',
    acousticNote: options.acousticNote ?? '未找到原音视频，仅检查字幕时间和置信度。',
    findings,
    summary: {
      totalFindings: findings.length,
      errorCount: findings.filter(f => f.severity === 'error').length,
      warningCount: findings.filter(f => f.severity === 'warning').length,
      affectedLineCount: flaggedLineIndices.length,
      flaggedLineIndices,
    },
  }
}
