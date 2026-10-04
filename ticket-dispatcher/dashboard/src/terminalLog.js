const OSC_SEQUENCE = /\u001b\][^\u0007\u001b]*(?:\u0007|\u001b\\)/g
const CSI_SEQUENCE = /\u001b\[[0-?]*[ -/]*[@-~]/g
const SINGLE_ESCAPE = /\u001b(?:[()][0-2A-Z]|[>=<]|[78DEHMNOZc])/g
const COUNTDOWN_LINE = /开票时间[：:].*剩余/
const ANIMATED_VERSION_LINE = /^bili-1\.2\.1$/
const TERMINAL_QR_LINE = /^[ █▀▄]{16,}$/
const TERMINAL_QR_MIN_LINES = 8
const TERMINAL_QR_QUIET_ZONE = 4

export function cleanTerminalText(value) {
  const segments = String(value ?? '').split('\r')
  const terminalLine = segments.length > 1
    ? (segments.at(-1) || segments.at(-2))
    : segments[0]
  const text = terminalLine
    .replace(OSC_SEQUENCE, '')
    .replace(CSI_SEQUENCE, '')
    .replace(SINGLE_ESCAPE, '')
    .replaceAll('\u001b', '')
    .trim()
  return ANIMATED_VERSION_LINE.test(text) ? '' : text
}

export function formatWorkerLog(entries, biliticket = false) {
  const output = []
  let countdownIndex = -1

  for (const entry of entries || []) {
    let line = String(entry?.line ?? '')
    if (biliticket) line = cleanTerminalText(line)
    if (!line) continue
    if (entry?.error) line = `[错误] ${line}`

    if (biliticket && COUNTDOWN_LINE.test(line)) {
      if (countdownIndex >= 0) output[countdownIndex] = line
      else {
        countdownIndex = output.length
        output.push(line)
      }
      continue
    }

    countdownIndex = -1
    output.push(line)
  }

  return output.join('\n')
}

function isTerminalQrLine(line) {
  return TERMINAL_QR_LINE.test(line) && /[█▀▄]/.test(line)
}

function terminalQrPath(lines, width) {
  const commands = []
  for (let row = 0; row < lines.length; row += 1) {
    const line = lines[row].padEnd(width, '█')
    for (let column = 0; column < width; column += 1) {
      const cell = line[column]
      for (let half = 0; half < 2; half += 1) {
        const isLight = cell === '█'
          || (cell === '▀' && half === 0)
          || (cell === '▄' && half === 1)
        if (isLight) continue
        const x = column + TERMINAL_QR_QUIET_ZONE
        const y = (row * 2) + half + TERMINAL_QR_QUIET_ZONE
        commands.push(`M${x} ${y}h1v1h-1z`)
      }
    }
  }
  return commands.join('')
}

function qrSegment(lines) {
  const contentWidth = Math.max(...lines.map(line => line.length))
  return {
    type: 'qr',
    width: contentWidth + (TERMINAL_QR_QUIET_ZONE * 2),
    height: (lines.length * 2) + (TERMINAL_QR_QUIET_ZONE * 2),
    path: terminalQrPath(lines, contentWidth),
  }
}

export function formatWorkerLogSegments(entries, biliticket = false) {
  const text = formatWorkerLog(entries, biliticket)
  if (!text) return []

  const lines = text.split('\n')
  const segments = []
  let textLines = []
  let qrLines = []

  const flushText = () => {
    if (!textLines.length) return
    segments.push({ type: 'text', text: textLines.join('\n') })
    textLines = []
  }
  const flushQr = () => {
    if (!qrLines.length) return
    if (qrLines.length >= TERMINAL_QR_MIN_LINES) {
      flushText()
      segments.push(qrSegment(qrLines))
    } else {
      textLines.push(...qrLines)
    }
    qrLines = []
  }

  for (const line of lines) {
    if (isTerminalQrLine(line)) {
      qrLines.push(line)
      continue
    }
    flushQr()
    textLines.push(line)
  }
  flushQr()
  flushText()
  return segments
}
