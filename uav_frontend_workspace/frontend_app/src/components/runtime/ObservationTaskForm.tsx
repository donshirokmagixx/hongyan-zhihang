import { useEffect, useRef, useState } from 'react'
import type { ObservationTask } from '@/types/observationTask'
import { useRunSelection } from '@/hooks/useRunSelection'
import { runtimeRequest } from '@/services/runtimeClient'
import { FeedbackButton } from '@/components/ui/FeedbackButton'
import { runKey } from '@/services/runProjection'

/** Creating a contract is separate from the explicit flight request in its control view. */
export function ObservationTaskForm() {
  const { connected, health, ref, select, refresh } = useRunSelection()
  const selectionKey = ref ? runKey(ref) : ''
  const selectionRef = useRef(selectionKey)
  const live = useRef(true)
  useEffect(() => { selectionRef.current = selectionKey }, [selectionKey])
  useEffect(() => { live.current = true; return () => { live.current = false } }, [])
  const [profileId, setProfileId] = useState('')
  const [artifactSha256, setArtifactSha256] = useState('')
  const [expectedExecutorInstance, setExecutorInstance] = useState('')
  const [landingPolicy, setLandingPolicy] = useState('return_and_land')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const [created, setCreated] = useState<ObservationTask | null>(null)
  async function create() {
    if (pending) return
    setPending(true); setError(''); setCreated(null)
    const origin = selectionRef.current
    try {
      const task = await runtimeRequest<ObservationTask>('/api/runtime/observation-tasks', {
        template: 'checkpoint_rgbd_return_v1',
        profileReference: { profileId: profileId.trim(), artifactSha256: artifactSha256.trim(), expectedExecutorInstance: expectedExecutorInstance.trim() },
        landingPolicy,
      })
      if (task.source !== 'observation_task' || !/^observation-task-[a-f0-9]{32}$/.test(task.id)) throw new Error('服务返回的观察任务身份不完整，请重新读取记录。')
      if (!live.current) return
      setCreated(task)
      if (selectionRef.current === origin) select({ source: 'observation_task', taskId: task.id, runId: task.runId, view: 'live' })
      refresh()
    } catch (reason) { if (live.current) setError(reason instanceof Error ? reason.message : String(reason)) }
    finally { if (live.current) setPending(false) }
  }
  return <section className="research-panel observation-task-form" id="bounded-observation-task">
    <div><h2>建立受限观察任务</h2><p className="runtime-note">固定单点流程：起飞 → 沿 NED 固定 +X 方向、相对原基地移动 0.4 m → 停稳采一组 RGBD → 返回原基地并降落。移动方向与机头朝向无关。此处只保存契约，启动需在任务总控单独提交。</p></div>
    <form onSubmit={event => { event.preventDefault(); void create() }}>
      <label htmlFor="observation-landing-policy">结束要求</label>
      <select id="observation-landing-policy" value={landingPolicy} disabled={pending} onChange={event => setLandingPolicy(event.target.value)}>
        <option value="return_and_land">返回原基地并降落</option>
        <option value="no_landing">不降落（保留要求，当前阻塞）</option>
      </select>
      {landingPolicy === 'no_landing' && <p className="runtime-warning" role="status">当前尚未验证空中保持与任务接续。可以保存这项要求，但任务不能启动。</p>}
      <details open>
        <summary>绑定已审核的本次准入资料</summary>
        <p className="runtime-note">使用当前场景的新鲜审核引用。启动时会再次检查代际与有效期；不会自动替换过期资料。</p>
        <label htmlFor="observation-profile-id">水平路线配置 ID</label>
        <input id="observation-profile-id" required pattern="horizontal-[a-f0-9]{32}" autoComplete="off" spellCheck={false} value={profileId} disabled={pending} onChange={event => setProfileId(event.target.value)} />
        <label htmlFor="observation-profile-sha">配置 SHA-256</label>
        <input id="observation-profile-sha" required pattern="[a-f0-9]{64}" maxLength={64} autoComplete="off" spellCheck={false} value={artifactSha256} disabled={pending} onChange={event => setArtifactSha256(event.target.value)} />
        <label htmlFor="observation-executor-id">审核对应的执行器实例 ID</label>
        <input id="observation-executor-id" required pattern="[a-zA-Z0-9_.:\-]{1,128}" maxLength={128} autoComplete="off" spellCheck={false} value={expectedExecutorInstance} disabled={pending} onChange={event => setExecutorInstance(event.target.value)} />
      </details>
      <p className="runtime-note">默认仅 1 次采集请求、8 MiB 文件预算、0.8 秒请求期限。目标身份和巡检完成仍需后续证据核验。</p>
      <FeedbackButton type="submit" className="research-primary" disabled={pending || !connected || Boolean(health?.maintenance)} pending={pending} loadingLabel="正在保存观察契约">保存受限观察契约</FeedbackButton>
    </form>
    {error && <p className="research-error" role="alert">{error}。请先刷新核对记录，避免在响应不明确时重复创建。</p>}
    {created && <p role="status">契约已保存{created.state === 'blocked' ? '，当前条件阻塞' : '，尚未启动飞行'}。<button type="button" className="runtime-button" onClick={() => select({ source: 'observation_task', taskId: created.id, runId: created.runId, view: 'live' })}>选择这项观察任务</button></p>}
  </section>
}
