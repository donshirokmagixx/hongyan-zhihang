import { useEffect, useMemo, useState } from 'react'
import { Download } from 'lucide-react'
import { fpvApi } from '@/services/fpvApi'
import type { FpvDataset, FpvDatasetDetail } from '@/types/fpv'

export function FpvDatasetPreview() {
  const [open, setOpen] = useState(false)
  const [datasets, setDatasets] = useState<FpvDataset[]>([])
  const [selectedId, setSelectedId] = useState('')
  const [detail, setDetail] = useState<FpvDatasetDetail | null>(null)
  const [error, setError] = useState('')
  const [reload, setReload] = useState(0)

  useEffect(() => {
    if (!open) return
    const controller = new AbortController()
    void fpvApi.datasets(controller.signal).then(result => {
      setDatasets(result.datasets)
      setSelectedId(previous => previous || result.datasets[0]?.id || '')
      setError('')
    }).catch(reason => { if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : '无法读取公开轨迹。') })
    return () => controller.abort()
  }, [open, reload])

  useEffect(() => {
    if (!open || !selectedId) return
    const controller = new AbortController()
    void fpvApi.dataset(selectedId, controller.signal).then(result => { setDetail(result); setError('') }).catch(reason => { if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : '轨迹读取失败。') })
    return () => controller.abort()
  }, [open, selectedId, reload])

  const path = useMemo(() => {
    if (!detail?.points.length || detail.record.id !== selectedId) return ''
    const xs = detail.points.map(p => p.position[0]); const ys = detail.points.map(p => p.position[1])
    const minX = Math.min(...xs); const minY = Math.min(...ys)
    const width = Math.max(1, Math.max(...xs) - minX); const height = Math.max(1, Math.max(...ys) - minY)
    const scale = Math.min(200 / width, 120 / height)
    return detail.points.map((p, i) => `${i ? 'L' : 'M'} ${(15 + (p.position[0] - minX) * scale + (200 - width * scale) / 2).toFixed(2)} ${(135 - (p.position[1] - minY) * scale - (120 - height * scale) / 2).toFixed(2)}`).join(' ')
  }, [detail, selectedId])
  const current = detail?.record.id === selectedId ? detail : null

  return <details className="fpv-dataset-preview fpv-import" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>公开轨迹参考</summary>
    <div className="fpv-dataset-content">
      <p className="fpv-field-help">真实参考轨迹 · 尚无算法估计。仅用于了解运动与数据格式，不计算定位准确率。</p>
      {datasets.length > 0 && <label className="fpv-field"><span>公开序列</span><select value={selectedId} onChange={event => { setSelectedId(event.target.value); setDetail(null) }}>{datasets.map(dataset => <option key={dataset.id} value={dataset.id}>{dataset.name}</option>)}</select></label>}
      {error && <div className="fpv-dataset-error" role="status"><p>{error}</p><button type="button" onClick={() => setReload(value => value + 1)}>重新读取</button></div>}
      {current ? <>
        <svg viewBox="0 0 230 155" role="img" aria-label={`${current.record.name} 参考轨迹的XY投影，未叠加算法估计`}><path d={path} fill="none" stroke="#a2b9cd" strokeWidth="1.5" /><text x="10" y="149" fill="#8b9ba8" fontSize="9">参考轨迹 / XY 投影</text></svg>
        <dl><div><dt>样本</dt><dd>{current.record.sampleCount.toLocaleString()}</dd></div><div><dt>时长</dt><dd>{current.record.durationS.toFixed(1)} s</dd></div><div><dt>轨迹长度</dt><dd>{current.record.trajectoryLengthM.toFixed(1)} m</dd></div><div><dt>数据许可</dt><dd>{current.record.license}</dd></div></dl>
        <a href={fpvApi.datasetDownloadUrl(selectedId)} download><Download size={13} />下载原始参考文件</a>
        {current.record.notes.map((note, index) => <p key={index} className="fpv-field-help">{note}</p>)}
      </> : !error && <p className="fpv-field-help" role="status">{datasets.length ? '正在读取参考轨迹…' : '正在读取已下载的公开序列…'}</p>}
    </div>
  </details>
}
