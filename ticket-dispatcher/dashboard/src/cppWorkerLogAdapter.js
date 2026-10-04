import { cleanCppLogLines } from './cppTerminalLog.js'

// WorkerConsole 是 B 站与 CPP 共用的原组件；它只读取 { line, ts } 形式的日志。
// CPP 接口保留 string[] 以兼容独立用户端，此处仅做展示层适配，不能改动 B 站日志链路。
export function cppWorkerLogEntries(payload) {
  return cleanCppLogLines(payload?.lines).map(line => ({ line }))
}
