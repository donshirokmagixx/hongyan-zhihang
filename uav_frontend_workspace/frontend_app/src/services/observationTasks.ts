import type { RunRef } from '../types/runView'
import type { ObservationTaskReport, MotionObservation } from '../types/observationTask'

const taskId = /^observation-task-[a-f0-9]{32}$/
const runId = /^vertical-[a-f0-9]{32}$/
const observationId = /^obs-[a-f0-9]{32}$/
const sha256 = /^[a-f0-9]{64}$/
const record = (value: unknown): value is Record<string, unknown> => value !== null && typeof value === 'object' && !Array.isArray(value)

/** Refuse mismatched identities before any original image or status is displayed. */
export function validateObservationTaskReport(ref: RunRef, report: ObservationTaskReport): void {
  const task = report?.task
  if (ref.source !== 'observation_task' || !taskId.test(ref.taskId)
    || !task || task.source !== 'observation_task' || task.id !== ref.taskId
    || (ref.runId !== null && ref.runId !== task.runId)
    || (task.runId !== null && !runId.test(task.runId))) throw new Error('有限观察任务与运行归属不匹配。')
  if (!record(task.contract) || task.contract.template !== 'checkpoint_rgbd_return_v1'
    || !record(report.contract) || JSON.stringify(task.contract) !== JSON.stringify(report.contract)
    || !Array.isArray(task.blockingReasons) || task.blockingReasons.some(issue => typeof issue !== 'string')) throw new Error('有限观察任务契约不完整或不一致。')
  const contract = task.contract
  const budget = contract.captureBudget
  const reference = contract.profileReference
  if (!record(reference) || !/^horizontal-[a-f0-9]{32}$/.test(reference.profileId)
    || !sha256.test(reference.artifactSha256) || typeof reference.expectedExecutorInstance !== 'string'
    || !/^[a-zA-Z0-9_.:-]{1,128}$/.test(reference.expectedExecutorInstance)
    || !['return_and_land', 'no_landing'].includes(contract.landingPolicy) || !record(budget)
    || budget.maxFrames !== 1 || !Number.isSafeInteger(budget.maxArtifactBytes) || budget.maxArtifactBytes < 1 || budget.maxArtifactBytes > 16777216
    || typeof budget.maxRequestSeconds !== 'number' || !Number.isFinite(budget.maxRequestSeconds) || budget.maxRequestSeconds <= 0 || budget.maxRequestSeconds > 1) throw new Error('任务准入引用、结束要求或采集预算无效。')
  if (!report.result || report.result.semanticMission !== 'unknown'
    || ['motion', 'capture', 'controlSession'].some(key => typeof report.result[key as keyof typeof report.result] !== 'string')) throw new Error('任务结果缺少分项核对，未展示完成结论。')
  const execution = report.execution
  if (execution && (!task.runId || execution.trial?.runId !== task.runId || !Array.isArray(execution.events))) throw new Error('实际执行记录不属于本次观察任务。')
  const capture = report.observationCapture
  if (capture && (!task.runId || capture.runId !== task.runId)) throw new Error('采集账本不属于本次运行。')
  if (capture?.packet && !validMotionObservation(capture.packet, task.runId)) throw new Error('原始观测身份、分辨率或工件引用不完整。')
  // Creation and dispatch events precede a run assignment and retain runId:null.
  // Only the task-owned event stream may contain those early events.
  if (!Array.isArray(report.events) || report.events.some(event => !record(event)
    || event.taskId !== task.id
    || (event.runId !== null && event.runId !== task.runId))) throw new Error('任务事件不属于所选任务或运行。')
  if (execution?.events.some(event => !record(event) || !task.runId || event.runId !== task.runId
    || (event.taskId !== undefined && event.taskId !== task.id))) throw new Error('原生执行事件不属于所选运行。')
  if (report.result.controlSession === 'released' && (execution?.trial.apiReleaseConfirmed !== true
    || execution.trial.groundStopConfirmed !== true || execution.trial.lastTelemetry?.landed !== true || execution.trial.lastTelemetry.apiControl !== false)) throw new Error('缺少原生接地与控制释放确认。')
}

export function validMotionObservation(packet: MotionObservation, expectedRun: string | null): boolean {
  return packet.ownerKind === 'motion_trial' && !('missionId' in packet) && expectedRun !== null && packet.runId === expectedRun
    && observationId.test(packet.observationId) && sha256.test(packet.sha256) && sha256.test(packet.depthSha256)
    && record(packet.intrinsics) && Number.isSafeInteger(packet.intrinsics.width) && packet.intrinsics.width > 0
    && Number.isSafeInteger(packet.intrinsics.height) && packet.intrinsics.height > 0
}

export function motionArtifactUrl(run: string, observation: string, name: 'rgb.png' | 'depth_planar.npy' | 'metadata.json'): string {
  if (!runId.test(run) || !observationId.test(observation)) throw new Error('原始观测引用格式不正确。')
  return `/api/runtime/horizontal-observation-trials/${run}/artifacts/${observation}/${name}`
}

/** Storage is required before a motion request; a missing reply never creates a new ID. */
export function observationCommandId(task: string, command: 'start' | 'abort'): string {
  if (!taskId.test(task)) throw new Error('任务身份格式不正确。')
  const key = `autms.observation-task.${task}.${command}`
  const existing = localStorage.getItem(key)
  if (existing) {
    if (!/^[a-zA-Z0-9_.:-]{1,128}$/.test(existing)) throw new Error('本地命令标识无效，请核对记录后再操作。')
    return existing
  }
  const id = `${command}-${crypto.randomUUID()}`
  localStorage.setItem(key, id)
  if (localStorage.getItem(key) !== id) throw new Error('无法保存命令标识，请检查浏览器存储后再操作。')
  return id
}

export const observationTaskStateNames: Record<string, string> = {
  draft: '待启动', blocked: '启动条件未满足', start_attempted: '已提交启动，正在核对', accepted: '执行请求已接受',
  dispatch_unknown: '启动回执不确定，保留占用', interrupted: '服务中断，未自动续接', abort_requested: '中止请求已提交，等待实际执行',
  reconciled: '结束状态已核对', running: '受限任务执行中', finalizing: '动作结束，等待采集核对',
  completed_unverified: '运动与采集结束，目标未核验', failed: '执行未通过',
  awaiting_reconciliation: '动作已结束，等待核对占用', ended_unconfirmed: '过程已核对，任务未确认',
  rejected: '启动前已拒绝',
}

export function observationResultText(kind: 'motion' | 'capture' | 'controlSession' | 'semanticMission', value: string): string {
  if (kind === 'semanticMission') return '目标未核验'
  const names: Record<string, string> = {
    passed: '运动通过', captured_unverified: '已采集，未作目标核验', released: '已接地并释放控制',
    active: '控制会话占用中', retained: '控制占用保留', pending: '待核对', unknown: '尚未确认',
    not_started: '尚未开始', not_collected: '尚未采集', unconfirmed: '未确认', failed: '未通过',
  }
  return names[value] || value
}
