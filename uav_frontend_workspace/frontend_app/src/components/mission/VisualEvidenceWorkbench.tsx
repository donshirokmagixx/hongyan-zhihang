import { useState } from 'react'
import type { MissionContract } from '@/domain/missionContract'

interface Observation {
  observationId: string; candidatePoiId: string; split: string; sessionId: string
  review: { state: string }; receivedAt: string
}
interface Library {
  index: { pois: Array<{ poiId: string; name: string }> }
  totalObservations: number
  observations: Observation[]
}
export function VisualEvidenceWorkbench({ contract }: { contract?: MissionContract }) {
  const [library, setLibrary] = useState<Library | null>(null)
  const [poiId, setPoiId] = useState('')
  const [sessionId, setSessionId] = useState('')
  const [acquisitionRunId, setAcquisitionRunId] = useState('')
  const [sceneVersion, setSceneVersion] = useState('')
  const [split, setSplit] = useState('reference')
  const [query, setQuery] = useState('')
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('先加载参考库。采集仅保存当前相机画面，不会移动无人机。')
  const [result, setResult] = useState<string | null>(null)
  async function load() {
    const response = await fetch('/api/m1/library')
    if (!response.ok) throw new Error('参考库读取失败')
    const data = await response.json() as Library
    setLibrary(data)
    setPoiId((current) => current || contract?.tasks[0]?.poiId || data.index.pois[0]?.poiId || '')
  }
  async function perform(action: 'load' | 'capture' | 'verify') {
    setBusy(true)
    try {
      if (action === 'load') { await load(); setNote('已加载参考库。未审核图像不会参与匹配。'); return }
      const response = await fetch(`/api/m1/${action}`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ poiId, sessionId, acquisitionRunId, sceneVersion, split, missionId: contract?.missionId, observationId: query }),
        signal: AbortSignal.timeout(25000),
      })
      const data = await response.json()
      if (!response.ok) throw new Error(data.error || '视觉操作失败')
      if (action === 'capture') {
        setNote('已保存当前画面。所选目标只是候选标签，需核实目标可见并审核。')
        if (split === 'query') setQuery(data.observationId)
        await load()
      } else {
        setNote('匹配仅为未校准的离线建议，不能确认巡检完成。')
        setResult(JSON.stringify(data, null, 2))
      }
    } catch (error) { setNote(error instanceof Error ? error.message : '操作失败') }
    finally { setBusy(false) }
  }
  return <details className="panel" style={{ padding: '1rem', marginTop: '1rem' }}>
    <summary>视觉证据工作台 · M1 原型</summary>
    <p>局部图像特征匹配基线；图文语义模型、阈值校准与完成监测尚未接通。</p>
    <button type="button" disabled={busy} onClick={() => void perform('load')}>加载参考库</button>
    {library && <>
      <p>{library.index.pois.length} 个目标 · 已采集 {library.totalObservations} 张 · 已审核 {library.observations.filter((o) => o.review.state === 'approved').length} 张（当前列表）</p>
      <label style={{ display: 'block' }}>候选目标 <select value={poiId} onChange={(e) => setPoiId(e.target.value)}>{library.index.pois.map((p) => <option key={p.poiId} value={p.poiId}>{p.name}</option>)}</select></label>
      <label style={{ display: 'block' }}>场景版本 <input value={sceneVersion} placeholder="city-v1" onChange={(e) => setSceneVersion(e.target.value)} /></label>
      <label style={{ display: 'block' }}>采集批次 <input value={sessionId} placeholder="ref-flight-01" onChange={(e) => setSessionId(e.target.value)} /></label>
      <label style={{ display: 'block' }}>采集所属 A* 运行编号 <input value={acquisitionRunId} placeholder="填写实际已完成航段的运行编号" onChange={(e) => setAcquisitionRunId(e.target.value)} /></label>
      <p>缺少运行编号的图片仅作诊断留档，不参与匹配。编号存在性检查不能代替操作者核实实际采集归属。</p>
      <label style={{ display: 'block' }}>用途 <select value={split} onChange={(e) => setSplit(e.target.value)}><option value="reference">待审核参考图</option><option value="query">独立查询图</option></select></label>
      <button type="button" disabled={busy || !sessionId || !sceneVersion} onClick={() => void perform('capture')}>保存当前 AirSim 画面</button>
      <p>参考图与查询图应来自独立采集批次。同一图像或同批次图像会被排除。</p>
      <label>查询图 <select value={query} onChange={(e) => setQuery(e.target.value)}><option value="">请选择</option>{library.observations.filter((o) => o.split === 'query').map((o) => <option value={o.observationId} key={o.observationId}>{o.observationId}</option>)}</select></label>
      <button type="button" disabled={busy || !query} onClick={() => void perform('verify')}>运行离线匹配</button>
      {library.observations.slice(0, 4).map((o) => <figure key={o.observationId} style={{ margin: '0.5rem 0' }}><img style={{ maxWidth: '100%' }} src={`/api/m1/image?observationId=${o.observationId}`} alt={`${o.candidatePoiId} 候选画面，审核状态 ${o.review.state}`} /><figcaption>{o.split} · {o.review.state} · {o.sessionId}</figcaption></figure>)}
    </>}
    <p role="status">{note}</p>
    {result && <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', maxHeight: 240, overflowY: 'auto' }}>{result}</pre>}
  </details>
}
