import path from 'node:path'
import { createHash } from 'node:crypto'
import { open, opendir, realpath } from 'node:fs/promises'
import type { LegacyRecord } from '../src/types/legacyRecord'

const RUN_NAME = /^\d{8}_\d{6}$/
const MAX_JSON_BYTES = 256 * 1024
const MAX_DIRECTORY_ENTRIES = 2048
const MAX_CANDIDATES = 80
const MAX_RECORDS = 20

const canonical = (value: string) => process.platform === 'win32' ? value.toLowerCase() : value
const samePath = (left: string, right: string) => canonical(left) === canonical(right)
const finiteNonNegative = (value: unknown) => typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : null

async function readMetrics(filePath: string): Promise<Buffer | null> {
  try {
    // Reject symlinks/junctions, including ones pointing elsewhere inside the workspace.
    if (!samePath(await realpath(filePath), filePath)) return null
    const file = await open(filePath, 'r')
    try {
      const stat = await file.stat()
      if (!stat.isFile() || stat.size > MAX_JSON_BYTES) return null
      const bytes = Buffer.alloc(MAX_JSON_BYTES + 1)
      let length = 0
      while (length < bytes.length) {
        const read = await file.read(bytes, length, bytes.length - length, null)
        if (!read.bytesRead) break
        length += read.bytesRead
      }
      return length > MAX_JSON_BYTES ? null : bytes.subarray(0, length)
    } finally {
      await file.close()
    }
  } catch {
    return null
  }
}

function parseRecord(bytes: Buffer, metricsPath: string, runId: string): LegacyRecord | null {
  let raw: Record<string, unknown>
  try {
    const parsed: unknown = JSON.parse(bytes.toString('utf8').replace(/^\uFEFF/, ''))
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return null
    raw = parsed as Record<string, unknown>
  } catch {
    return null
  }
  // Recognise the actual A* writer schema; arbitrary JSON is not a navigation record.
  if (typeof raw.end_reason !== 'string' || !('success' in raw) || !Array.isArray(raw.start_xy) || !Array.isArray(raw.goal_xy)) return null
  const args = raw.args && typeof raw.args === 'object' && !Array.isArray(raw.args) ? raw.args as Record<string, unknown> : {}
  const consistentOutcome = typeof raw.success === 'boolean' && raw.success === (raw.end_reason === 'goal_reached')
  const limitations = [
    '已核对原始 A* 指标文件及 SHA-256；文件存在不代表通过新研究任务验收。',
    '旧日志未提供经校准的视觉证据，巡检完成和任务成功保持未知。',
    '未从计划路径推断实际轨迹；本适配器不投影历史轨迹。',
    '原始指标没有带时区的采集时间，记录时间保持未知。',
  ]
  if (args.altitude_lock_mode === 'clamp') limitations.push('原日志采用 clamp 位姿钳制，仅可作为旧导航记录，不是正常动力学验证。')
  if (typeof raw.success !== 'boolean') limitations.push('原始 success 不是布尔值，导航结论保持未知。')
  else if (!consistentOutcome) limitations.push('原始 success 与 end_reason 相互矛盾，导航结论保持未知。')
  return {
    id: `legacy-astar-${createHash('sha256').update(`astar_runs/${runId}/metrics.json`).digest('hex').slice(0, 16)}`,
    title: `A* 导航 · ${runId}`,
    runId,
    recordedAt: null,
    source: 'legacy_verified',
    sourcePath: metricsPath.replaceAll('\\', '/'),
    sha256: createHash('sha256').update(bytes).digest('hex'),
    navigationSuccess: consistentOutcome ? raw.success as boolean : null,
    inspectionComplete: 'unknown',
    missionSuccess: 'unknown',
    durationSeconds: finiteNonNegative(raw.runtime_sec),
    plannedLengthM: finiteNonNegative(raw.planned_length_m),
    actualPath: null,
    limitations,
  }
}

/** Reads only the fixed A* log location; callers cannot supply a source file or subdirectory. */
export async function readLegacyRecords(appRoot: string): Promise<{ records: LegacyRecord[] }> {
  try {
    const workspace = await realpath(path.resolve(appRoot, '../..'))
    const source = path.join(workspace, 'A_No_CNN 150K', 'logs', 'astar_runs')
    if (!samePath(await realpath(source), source)) return { records: [] }
    const candidates: string[] = []
    const directory = await opendir(source)
    let scanned = 0
    for await (const entry of directory) {
      if (++scanned > MAX_DIRECTORY_ENTRIES) break
      if (entry.isDirectory() && !entry.isSymbolicLink() && RUN_NAME.test(entry.name)) candidates.push(entry.name)
    }
    const records: LegacyRecord[] = []
    for (const runId of candidates.sort().reverse().slice(0, MAX_CANDIDATES)) {
      const metricsPath = path.join(source, runId, 'metrics.json')
      const bytes = await readMetrics(metricsPath)
      const record = bytes ? parseRecord(bytes, metricsPath, runId) : null
      if (record) records.push(record)
      if (records.length >= MAX_RECORDS) break
    }
    return { records }
  } catch {
    return { records: [] }
  }
}
