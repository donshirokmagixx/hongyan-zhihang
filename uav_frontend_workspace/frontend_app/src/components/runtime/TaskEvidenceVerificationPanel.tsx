import { useEffect, useId, useRef, useState } from 'react'
import type { TaskVerification, VerificationRequest, VerificationSource, VerificationSummary } from '@/types/taskVerification'
import { useRunSelection } from '@/hooks/useRunSelection'
import { runtimeRequest } from '@/services/runtimeClient'
import {
  acknowledgeVerificationRequest, pendingVerificationRequest, prepareVerificationRequest,
  validateTaskVerification, validateVerificationList, verificationListUrl,
  verificationReasonText, verificationSourceKey, verificationStateText, verificationSummaryId,
} from '@/services/taskVerification'
import { DetailDrawer } from '@/components/ui/DetailDrawer'
import { FeedbackButton } from '@/components/ui/FeedbackButton'
import './taskEvidenceVerification.css'

interface ReadState {
  key: string
  revision: number
  snapshot: TaskVerification | null
  summaries: VerificationSummary[]
  error: string
}
const message = (error: unknown) => error instanceof Error ? error.message : String(error)
const time = (value: string) => new Date(value).toLocaleString('zh-CN', { hour12: false })

export function TaskEvidenceVerificationPanel({ source }: { source: VerificationSource }) {
  return <VerificationPanel key={verificationSourceKey(source)} source={source} />
}

function VerificationPanel({ source }: { source: VerificationSource }) {
  const { health, connected } = useRunSelection()
  const available = health?.capabilities.taskEvidenceVerification === true
  const sourceKey = verificationSourceKey(source)
  const key = `${sourceKey}:${health?.instanceId || ''}`
  const headingId = useId()
  const tableId = useId()
  const [revision, setRevision] = useState(0)
  const [read, setRead] = useState<ReadState>({ key: '', revision: -1, snapshot: null, summaries: [], error: '' })
  const visible = read.key === key ? read : null
  const snapshot = visible?.snapshot ?? null
  const [busy, setBusy] = useState(false)
  const [saveError, setSaveError] = useState('')
  const [notice, setNotice] = useState('')
  const [pendingRequest, setPendingRequest] = useState<VerificationRequest | null>(() => {
    try { return pendingVerificationRequest(source) } catch { return null }
  })
  const [showAll, setShowAll] = useState(false)
  const [detail, setDetail] = useState<{ verificationId: string; nodeId?: string } | null>(null)
  const live = useRef(true)
  const saving = useRef(false)
  const readingAbort = useRef<AbortController | null>(null)
  const savingAbort = useRef<AbortController | null>(null)
  useEffect(() => {
    live.current = true
    return () => { live.current = false; savingAbort.current?.abort() }
  }, [key, available, connected])

  useEffect(() => {
    if (!available || !connected) return
    const abort = new AbortController()
    readingAbort.current = abort
    async function load() {
      try {
        const response = await runtimeRequest<{ verifications: VerificationSummary[] }>(verificationListUrl(source), undefined, abort.signal)
        const summaries = validateVerificationList(source, response)
        let value: TaskVerification | null = null
        if (summaries[0]) {
          const id = verificationSummaryId(summaries[0])
          value = await runtimeRequest<TaskVerification>(`/api/runtime/task-verifications/${id}`, undefined, abort.signal)
          validateTaskVerification(source, value)
          if (value.verificationId !== id) throw new Error('读取的快照与列表编号不一致。')
        }
        if (!abort.signal.aborted) setRead({ key, revision, snapshot: value, summaries, error: '' })
      } catch (error) {
        if (!abort.signal.aborted) setRead(previous => ({ key, revision, snapshot: previous.key === key ? previous.snapshot : null, summaries: previous.key === key ? previous.summaries : [], error: message(error) }))
      }
    }
    void load()
    return () => { abort.abort(); if (readingAbort.current === abort) readingAbort.current = null }
    // The serialized identity contains every source field and the service instance.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, available, connected, revision])

  async function save() {
    if (saving.current || !available || !connected || health?.maintenance) return
    saving.current = true; setBusy(true); setSaveError(''); setNotice('')
    readingAbort.current?.abort()
    const abort = new AbortController(); savingAbort.current = abort
    try {
      const payload = prepareVerificationRequest(source, snapshot?.verificationId)
      setPendingRequest(payload)
      const value = await runtimeRequest<TaskVerification>('/api/runtime/task-verifications', payload, abort.signal)
      validateTaskVerification(source, value)
      if (!live.current || abort.signal.aborted) return
      setRead(previous => ({ key, revision, snapshot: value, summaries: previous.key === key ? previous.summaries : [], error: '' }))
      acknowledgeVerificationRequest(payload)
      setPendingRequest(null)
      setNotice('证据核验快照已保存，原任务结果仍按原始记录展示。')
    } catch (error) {
      if (live.current && !abort.signal.aborted) setSaveError(`${message(error)} 请核对保存结果；不会自动重发请求。`)
    } finally {
      saving.current = false
      if (savingAbort.current === abort) savingAbort.current = null
      if (live.current) { setBusy(false); setRevision(value => value + 1) }
    }
  }

  if (!available) return null
  const loading = connected && (!visible || visible.revision !== revision)
  const evaluations = new Map(snapshot?.evaluation.nodes.map(node => [node.nodeId, node]) ?? [])
  const rows = snapshot?.graph.nodes ?? []
  const displayedRows = showAll ? rows : rows.slice(0, 8)
  const detailSnapshot = detail?.verificationId === snapshot?.verificationId ? snapshot : null
  const detailNode = detailSnapshot?.graph.nodes.find(node => node.nodeId === detail?.nodeId)
  const detailPayload = detailNode ? { condition: detailNode, evaluation: evaluations.get(detailNode.nodeId) } : detailSnapshot
  const state = snapshot?.evaluation.overallState
  const subjectName = snapshot?.subject === 'operational_flow' ? '执行事实核验' : '任务条件核验'
  return <section className="runtime-panel task-verification-panel" aria-labelledby={headingId} aria-busy={busy || loading}>
    <div className="runtime-panel__heading task-verification-heading">
      <div><h2 id={headingId}>任务证据与依赖核验</h2><p className="runtime-note">按已保存记录核对条件，保留缺失证据与依赖关系。</p></div>
      <div className="task-verification-actions">
        <button type="button" className="runtime-button" disabled={busy || loading || !connected} onClick={() => setRevision(value => value + 1)}>刷新核验记录</button>
        <FeedbackButton type="button" className="runtime-button" pending={busy} loadingLabel="核验并保存中" disabled={busy || loading || !connected || Boolean(health?.maintenance)} onClick={() => void save()}>{pendingRequest ? '核对上次保存结果' : '保存证据核验快照'}</FeedbackButton>
      </div>
    </div>
    <p className="runtime-note">保存快照只读取已有记录，不采图或执行动作。{!connected && '运行时未连接，保留最后确认的快照。'}</p>
    {visible?.error && <p className="runtime-warning" role="alert">无法读取最新核验：{visible.error}{snapshot ? ' 当前保留最后确认的快照。' : ''}</p>}
    {saveError && <p className="runtime-warning" role="alert">{saveError}</p>}
    {notice && <p className="runtime-note" role="status">{notice}</p>}
    {pendingRequest && !busy && <p className="runtime-note">有一项已记录的保存请求待核对，再次点击会使用同一请求身份。</p>}
    {loading && !snapshot ? <div className="task-verification-loading" role="status"><p>正在读取已有核验快照……</p><span className="ui-skeleton" aria-hidden="true" /></div>
      : !snapshot ? <div className="runtime-empty"><strong>尚无已保存的证据核验</strong><p>保存首份快照后，可逐项查看哪些条件有支持、哪些仍未确认。读取页面不会自动建立快照。</p></div>
        : <>
          <div className="task-verification-summary">
            <p><strong>{subjectName}：{verificationStateText(state!, snapshot.subject)}</strong><span>语义目标：尚未核验</span></p>
            <p className="runtime-note">核验截至 <time dateTime={snapshot.asOf}>{time(snapshot.asOf)}</time> · 已保存 {visible?.summaries.length || 1} 份</p>
          </div>
          {snapshot.sourceIssues.length > 0 && <p className="runtime-warning">有 {snapshot.sourceIssues.length} 项来源信息需要核对，相关条件保持未确认。可在详情中查看原始原因。</p>}
          <table id={tableId} className="task-verification-table">
            <caption className="task-verification-sr-only">本次快照的条件、证据支持与时间范围</caption>
            <thead><tr><th scope="col">条件</th><th scope="col">支持情况</th><th scope="col">时间范围</th><th scope="col">核对说明</th><th scope="col"><span className="task-verification-sr-only">依据</span></th></tr></thead>
            <tbody>{displayedRows.map(node => {
              const result = evaluations.get(node.nodeId)!
              return <tr key={node.nodeId}>
                <th scope="row">{node.label}</th>
                <td data-state={result.state}><span className="task-verification-mobile-label" aria-hidden="true">支持情况</span>{verificationStateText(result.state, snapshot.subject)}</td>
                <td><span className="task-verification-mobile-label" aria-hidden="true">时间范围</span>{node.temporalScope === 'historical_fact' ? '已记录的历史事实' : '核验时的当前状态'}</td>
                <td><span className="task-verification-mobile-label" aria-hidden="true">核对说明</span>{result.reasons.length ? [...new Set(result.reasons.map(verificationReasonText))].join('；') : result.state === 'satisfied' ? '来源与适用条件有支持' : '尚无充分支持'}</td>
                <td><button type="button" className="runtime-button" aria-label={`查看${node.label}的核验依据`} onClick={() => setDetail({ verificationId: snapshot.verificationId, nodeId: node.nodeId })}>查看依据</button></td>
              </tr>
            })}</tbody>
          </table>
          {rows.length > 8 && <button type="button" className="runtime-button task-verification-expand" aria-expanded={showAll} aria-controls={tableId} onClick={() => setShowAll(value => !value)}>{showAll ? '收起条件列表' : `展开其余 ${rows.length - 8} 个条件`}</button>}
          {snapshot.comparison && <p className="runtime-note task-verification-impact">与前份快照比较：{snapshot.comparison.changedNodeIds.length} 个条件变化，{snapshot.comparison.impact.evidenceAffectedNodeIds.length} 个条件受证据依赖影响，{snapshot.comparison.impact.orderRecheckNodeIds.length} 个条件需复核顺序；{snapshot.comparison.impact.unaffectedNodeIds.length} 个条件未受影响。</p>}
          <div className="task-verification-footer"><button type="button" className="runtime-button" onClick={() => setDetail({ verificationId: snapshot.verificationId })} aria-haspopup="dialog">来源、依赖与快照详情</button><a className="runtime-inline-link" href={`/api/runtime/task-verifications/${snapshot.verificationId}`} target="_blank" rel="noreferrer">原始核验快照</a></div>
        </>}
    <DetailDrawer open={Boolean(detailSnapshot)} onClose={() => setDetail(null)} title={detailNode ? '条件核验依据' : '核验来源与依赖'} description="历史事实与当前状态分别核验；依赖影响仅用于说明，不会自动执行恢复动作。"><pre>{detailPayload && JSON.stringify(detailPayload, null, 2)}</pre></DetailDrawer>
  </section>
}
