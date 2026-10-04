import { cleanTerminalText } from './terminalLog.js'

const MOJIBAKE_CSI_SEQUENCE = /\uFFFD\[[0-?]*[ -/]*[@-~]/g
const CPP_COUNTDOWN_VALUE = /^(?:\d+\s*天\s*)?\d{1,3}:\d{2}:\d{2}$/
const CPP_COUNTDOWN_LINE = /^(.*开票时间为\s*[:：][\s\S]*?[,，]\s*距离开票还有\s*[:：])(?:\s*((?:\d+\s*天\s*)?\d{1,3}:\d{2}:\d{2}))?\s*$/

function cleanCppTerminalText(value) {
  const source = String(value ?? '').replace(MOJIBAKE_CSI_SEQUENCE, '')
  const frames = source.split('\r')
  const latest = cleanTerminalText(frames.at(-1) || frames.at(-2) || '')
  if (frames.length < 2 || !CPP_COUNTDOWN_VALUE.test(latest)) return latest

  for (let index = frames.length - 2; index >= 0; index -= 1) {
    const header = cleanTerminalText(frames[index])
    const match = header.match(CPP_COUNTDOWN_LINE)
    if (match) return `${match[1].trim()} ${latest}`
  }
  return latest
}

function collapseCppSaleCountdown(lines) {
  const result = []
  let countdownIndex = -1

  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index].replace(
      /\s*\n\s*(?=(?:\d+\s*天\s*)?\d{1,3}:\d{2}:\d{2}\s*$)/,
      ' ',
    )
    const match = line.match(CPP_COUNTDOWN_LINE)
    if (!match) {
      countdownIndex = -1
      result.push(line)
      continue
    }

    let countdown = String(match[2] || '').trim()
    if (!countdown && CPP_COUNTDOWN_VALUE.test(String(lines[index + 1] || '').trim())) {
      countdown = String(lines[index + 1]).trim()
      index += 1
    }
    // cppticket 原生终端在同一行覆盖秒数，网页不把它拆成两行。
    const collapsedLine = `${match[1].trim()}${countdown ? ` ${countdown}` : ''}`
    if (countdownIndex >= 0) {
      result[countdownIndex] = collapsedLine
      continue
    }
    countdownIndex = result.length
    result.push(collapsedLine)
  }

  return result
}

export function cleanCppLogLines(lines) {
  const cleaned = (Array.isArray(lines) ? lines : [])
    .map(cleanCppTerminalText)
    .filter(Boolean)
  return collapseCppSaleCountdown(cleaned)
}
