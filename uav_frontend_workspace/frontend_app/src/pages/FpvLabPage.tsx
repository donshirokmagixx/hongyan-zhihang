import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { ArrowLeft, ArrowRight, Check, ChevronRight, Download, FlaskConical, Pause, Play, RefreshCw, RotateCcw, Square } from 'lucide-react'
import { fpvApi } from '@/services/fpvApi'
import type { FpvCatalog, FpvConfig, FpvMetrics, FpvRun, FpvRunState, FpvSample } from '@/types/fpv'
import { FpvDatasetPreview } from './FpvDatasetPreview'
import './fpvLab.css'

const defaults: FpvConfig = { templateId: 'slalom', algorithm: 'naive', durationS: 30, seed: 42, delayMs: 180, dropoutRate: 0.15, positionNoiseM: 0.15, accelNoiseMps2: 0.15, accelBiasMps2: 0.08, failureThresholdM: 1, blackout: false }
const stateNames: Record<FpvRunState, string> = { queued: '排队中', running: '计算中', completed: '已完成', failed: '运行失败', cancelled: '已取消' }
const algorithmNames = { naive: '直接接收更新', timestamp_replay: '时间戳回溯更新' }
const templateNames = { slalom: '连续转弯', figure8: '八字轨迹' }
const emptySamples: FpvSample[] = []
const active = (run?: FpvRun | null) => run?.state === 'queued' || run?.state === 'running'
const syntheticConfig = (config: FpvRun['config']): config is FpvConfig => 'templateId' in config
const runAlgorithm = (run: FpvRun) => syntheticConfig(run.config) ? algorithmNames[run.config.algorithm] : '轨迹关联评价'
const runTemplate = (run: FpvRun) => syntheticConfig(run.config) ? templateNames[run.config.templateId] : run.config.name
const runSeed = (run: FpvRun) => syntheticConfig(run.config) ? `seed ${run.config.seed}` : '导入轨迹'
const number = (value: number | null | undefined, digits = 2) => value == null || !Number.isFinite(value) ? '—' : value.toFixed(digits)
const formatTime = (value: string) => new Date(value).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false })
const errorMessage = (error: unknown) => error instanceof Error ? error.message : '请求未完成，请稍后重试。'
function storedSelection() { try { return localStorage.getItem('fpv-lab:selected:v1') || '' } catch { return '' } }

function sampled(points: FpvSample[], limit = 850) {
  const step = Math.max(1, Math.ceil(points.length / limit))
  return points.filter((point, index) => index % step === 0 || index === points.length - 1 || point.gapBefore || points[index + 1]?.gapBefore)
}
function nearestTimeIndex(samples: FpvSample[], target: number) {
  if (samples.length < 2) return 0
  let lower = 0; let upper = samples.length - 1
  while (lower < upper) { const middle = Math.floor((lower + upper) / 2); if (samples[middle].t < target) lower = middle + 1; else upper = middle }
  return lower > 0 && target - samples[lower - 1].t < samples[lower].t - target ? lower - 1 : lower
}
function segmentedPath(samples: FpvSample[], point: (sample: FpvSample) => string) {
  return samples.map((sample, index) => `${index === 0 || sample.gapBefore ? 'M' : 'L'} ${point(sample)}`).join(' ')
}
function errorExtrema(samples: FpvSample[], limit = 850) {
  if (samples.length <= limit) return samples
  const keep = new Set([0, samples.length - 1])
  const width = Math.max(1, Math.ceil(samples.length / (limit / 2)))
  for (let start = 0; start < samples.length; start += width) {
    let lowest = start; let highest = start
    for (let index = start; index < Math.min(start + width, samples.length); index++) {
      if (samples[index].errorM < samples[lowest].errorM) lowest = index
      if (samples[index].errorM > samples[highest].errorM) highest = index
      if (samples[index].gapBefore) { keep.add(index); if (index > 0) keep.add(index - 1) }
    }
    keep.add(lowest); keep.add(highest)
  }
  return [...keep].sort((a, b) => a - b).map(index => samples[index])
}
const numericAssociation = (value: unknown) => typeof value === 'number' && Number.isFinite(value) ? value : null

function TraceView({ samples, compare, cursor }: { samples: FpvSample[]; compare?: FpvSample[]; cursor: number }) {
  const geometry = useMemo(() => {
    if (!samples.length) return null
    const points = sampled(samples)
    const other = compare ? sampled(compare) : []
    let minX = Infinity; let maxX = -Infinity; let minY = Infinity; let maxY = -Infinity
    for (const collection of [samples, compare || emptySamples]) for (const sample of collection) for (const p of [sample.reference, sample.estimate]) {
      minX = Math.min(minX, p[0]); maxX = Math.max(maxX, p[0]); minY = Math.min(minY, p[1]); maxY = Math.max(maxY, p[1])
    }
    const scale = Math.min(650 / Math.max(maxX - minX, 1), 280 / Math.max(maxY - minY, 1))
    const x = (v: number) => 40 + (v - minX) * scale + (650 - (maxX - minX) * scale) / 2
    const y = (v: number) => 320 - (v - minY) * scale - (280 - (maxY - minY) * scale) / 2
    const path = (items: FpvSample[], key: 'reference' | 'estimate') => segmentedPath(items, p => `${x(p[key][0]).toFixed(2)},${y(p[key][1]).toFixed(2)}`)
    return { x, y, reference: path(points, 'reference'), estimate: path(points, 'estimate'), other: path(other, 'estimate'), width: maxX - minX, height: maxY - minY }
  }, [samples, compare])
  if (!geometry || !samples.length) return <div className="fpv-empty-plot"><FlaskConical size={30} strokeWidth={1.3} /><strong>从一次可重复的实验开始</strong><p>设置左侧参数并运行。轨迹、误差和失败片段将在计算后显示。</p></div>
  const point = samples[Math.min(cursor, samples.length - 1)]
  return <svg className="fpv-trajectory" viewBox="0 0 730 360" role="img" aria-label="XY 俯视轨迹，灰色为参考，蓝色为估计；圆点对应当前回放时间">
    <defs><pattern id="fpv-grid" width="36" height="36" patternUnits="userSpaceOnUse"><path d="M 36 0 L 0 0 0 36" fill="none" stroke="#26313a" strokeWidth="0.7" /></pattern></defs>
    <rect width="730" height="360" fill="url(#fpv-grid)" />
    <path d={geometry.reference} fill="none" stroke="#8a98a6" strokeWidth="1.8" strokeDasharray="6 5" />
    {geometry.other && <path d={geometry.other} fill="none" stroke="#d9b783" strokeWidth="1.7" opacity="0.85" />}
    <path d={geometry.estimate} fill="none" stroke="#91bde9" strokeWidth="2" />
    <line x1={geometry.x(point.reference[0])} y1={geometry.y(point.reference[1])} x2={geometry.x(point.estimate[0])} y2={geometry.y(point.estimate[1])} stroke="#e5a39a" strokeWidth="1.5" />
    <circle cx={geometry.x(point.reference[0])} cy={geometry.y(point.reference[1])} r="4" fill="#bcc6d1" />
    <circle cx={geometry.x(point.estimate[0])} cy={geometry.y(point.estimate[1])} r="5" fill="#91bde9" stroke="#11171d" strokeWidth="2" />
    <text x="16" y="22" fill="#8b9ba8" fontSize="11">XY / 米 · {number(geometry.width, 1)} × {number(geometry.height, 1)}</text>
    <text x="16" y="343" fill="#8b9ba8" fontSize="11">二维投影 · 误差指标按完整三维轨迹计算</text>
  </svg>
}

function ErrorView({ run, compare, cursor, onSeek }: { run: FpvRun; compare?: FpvRun | null; cursor: number; onSeek: (index: number) => void }) {
  const samples = run.result?.samples || emptySamples
  const threshold = run.config.failureThresholdM
  const chart = useMemo(() => {
    if (!samples.length) return null
    const points = errorExtrema(samples)
    const other = errorExtrema(compare?.result?.samples || emptySamples)
    const maximum = Math.max(threshold * 1.25, samples.reduce((max, point) => Math.max(max, point.errorM), 0), (compare?.result?.samples || emptySamples).reduce((max, point) => Math.max(max, point.errorM), 0)) * 1.08
    const duration = samples[samples.length - 1].t || 1
    const x = (t: number) => 42 + t / duration * 650
    const y = (error: number) => 145 - error / maximum * 118
    const path = (values: FpvSample[]) => segmentedPath(values, p => `${x(p.t).toFixed(2)},${y(p.errorM).toFixed(2)}`)
    return { x, y, maximum, duration, path: path(points), other: path(other) }
  }, [samples, compare, threshold])
  if (!chart) return null
  return <svg className="fpv-error-chart" viewBox="0 0 730 180" role="img" aria-label="随时间变化的位置误差，虚线为超差阈值；可点击跳转时间" onClick={event => {
    const rect = event.currentTarget.getBoundingClientRect()
    const ratio = Math.min(1, Math.max(0, ((event.clientX - rect.left) / rect.width * 730 - 42) / 650))
    onSeek(nearestTimeIndex(samples, ratio * chart.duration))
  }}>
    {[0, 0.5, 1].map(fraction => <g key={fraction}><line x1="42" x2="692" y1={chart.y(chart.maximum * fraction)} y2={chart.y(chart.maximum * fraction)} stroke="#303a44" strokeWidth="0.7" /><text x="34" y={chart.y(chart.maximum * fraction) + 4} textAnchor="end" fontSize="10" fill="#95a4b2">{number(chart.maximum * fraction, 1)}</text></g>)}
    {(run.result?.failureWindows || []).map((window, index) => <rect key={index} x={chart.x(window.startS)} y="24" width={Math.max(1, chart.x(window.endS) - chart.x(window.startS))} height="121" fill="#d88c80" opacity="0.1" />)}
    <line x1="42" x2="692" y1={chart.y(threshold)} y2={chart.y(threshold)} stroke="#c29283" strokeDasharray="4 4" />
    {chart.other && <path d={chart.other} fill="none" stroke="#d9b783" strokeWidth="1.5" />}
    <path d={chart.path} fill="none" stroke="#91bde9" strokeWidth="1.8" />
    <line x1={chart.x(samples[Math.min(cursor, samples.length - 1)].t)} x2={chart.x(samples[Math.min(cursor, samples.length - 1)].t)} y1="24" y2="145" stroke="#e5eaf0" opacity="0.6" />
    {[0, 0.25, 0.5, 0.75, 1].map(fraction => <text key={fraction} x={chart.x(chart.duration * fraction)} y="166" textAnchor="middle" fontSize="10" fill="#95a4b2">{number(chart.duration * fraction, 1)} s</text>)}
    <text x="42" y="14" fontSize="10" fill="#95a4b2">位置误差 / 米</text>
  </svg>
}

const metricRows: { key: keyof FpvMetrics; label: string; unit: string; digits?: number; scale?: number }[] = [
  { key: 'rmseM', label: '位置 RMSE', unit: 'm' }, { key: 'p95ErrorM', label: 'P95 位置误差', unit: 'm' },
  { key: 'maxErrorM', label: '最大误差', unit: 'm' }, { key: 'failureDurationS', label: '超差时长', unit: 's' },
  { key: 'failureRate', label: '超差占比', unit: '%', scale: 100, digits: 1 },
  { key: 'recoveryTimeS', label: '已恢复片段均时', unit: 's' }, { key: 'p95ComputeMs', label: 'P95 更新耗时', unit: 'ms', digits: 3 },
]

export function FpvLabPage() {
  const [config, setConfig] = useState<FpvConfig>({ ...defaults })
  const [catalog, setCatalog] = useState<FpvCatalog | null>(null)
  const [runs, setRuns] = useState<FpvRun[]>([])
  const [selectedId, setSelectedId] = useState(storedSelection)
  const [selected, setSelected] = useState<FpvRun | null>(null)
  const [compareId, setCompareId] = useState('')
  const [comparison, setComparison] = useState<FpvRun | null>(null)
  const [connected, setConnected] = useState(false)
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const [cursor, setCursor] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [referenceFile, setReferenceFile] = useState<File | null>(null)
  const [estimateFile, setEstimateFile] = useState<File | null>(null)
  const [importName, setImportName] = useState('我的轨迹评价')
  const [alignment, setAlignment] = useState<'none' | 'se3'>('none')
  const refreshVersion = useRef(0)
  const playbackTime = useRef(0)
  const samples = selected?.result?.samples || emptySamples
  const sample = samples[Math.min(cursor, Math.max(0, samples.length - 1))]
  const fairComparison = Boolean(selected?.result?.observationDigest && comparison?.result?.observationDigest === selected.result.observationDigest && comparison?.sourceKind === 'synthetic_sensor_replay' && selected?.sourceKind === 'synthetic_sensor_replay' && comparison?.config.failureThresholdM === selected?.config.failureThresholdM && comparison?.result?.engineVersion === selected?.result?.engineVersion)
  const shownComparison = fairComparison ? comparison : null
  const hasActive = runs.some(active) || active(selected) || active(comparison)

  useEffect(() => {
    const original = document.title
    document.title = 'FPV Lab · 算法实验工作台'
    return () => { document.title = original }
  }, [])

  const refresh = useCallback(async (signal?: AbortSignal) => {
    const version = ++refreshVersion.current
    try {
      const [healthResponse, listingResponse, detailResponse, otherResponse] = await Promise.allSettled([
        fpvApi.health(signal), fpvApi.list(signal), selectedId ? fpvApi.get(selectedId, signal) : Promise.resolve(null),
        compareId ? fpvApi.get(compareId, signal) : Promise.resolve(null),
      ])
      if (signal?.aborted || version !== refreshVersion.current) return
      if (healthResponse.status === 'rejected') throw healthResponse.reason
      if (listingResponse.status === 'rejected') throw listingResponse.reason
      setConnected(healthResponse.value.ready); setRuns(listingResponse.value.runs)
      if (detailResponse.status === 'fulfilled' && detailResponse.value) setSelected(detailResponse.value)
      if (otherResponse.status === 'fulfilled' && otherResponse.value) setComparison(otherResponse.value)
      if (detailResponse.status === 'rejected' && !listingResponse.value.runs.some(run => run.id === selectedId)) {
        setSelectedId(''); setSelected(null); setCompareId(''); setComparison(null)
        try { localStorage.removeItem('fpv-lab:selected:v1') } catch { /* stale selection is cleared in memory */ }
      }
      if (otherResponse.status === 'rejected' && !listingResponse.value.runs.some(run => run.id === compareId)) { setCompareId(''); setComparison(null) }
      setError('')
    } catch (err) {
      if (!signal?.aborted && version === refreshVersion.current) { setConnected(false); setError(errorMessage(err)) }
    }
  }, [selectedId, compareId])

  useEffect(() => {
    const controller = new AbortController()
    void refresh(controller.signal)
    void fpvApi.catalog(controller.signal).then(setCatalog).catch(() => {})
    const timer = window.setInterval(() => void refresh(controller.signal), hasActive ? 1200 : 8000)
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [refresh, hasActive])

  useEffect(() => {
    if (!playing || samples.length < 2) return
    const timer = window.setInterval(() => {
      playbackTime.current = Math.min(samples[samples.length - 1].t, playbackTime.current + 0.1)
      setCursor(nearestTimeIndex(samples, playbackTime.current))
      if (playbackTime.current >= samples[samples.length - 1].t) setPlaying(false)
    }, 100)
    return () => window.clearInterval(timer)
  }, [playing, samples])

  function chooseRun(id: string) {
    setSelectedId(id); setSelected(runs.find(run => run.id === id) || null); setCursor(0); setPlaying(false)
    setCompareId(''); setComparison(null)
    try { localStorage.setItem('fpv-lab:selected:v1', id) } catch { /* selection remains usable */ }
  }
  function change<K extends keyof FpvConfig>(key: K, value: FpvConfig[K]) { setConfig(previous => ({ ...previous, [key]: value })) }
  async function perform(operation: () => Promise<FpvRun>, compare = false) {
    setPending(true); setError('')
    try {
      const run = await operation()
      setRuns(previous => [run, ...previous.filter(item => item.id !== run.id)])
      if (compare) { setCompareId(run.id); setComparison(run) }
      else { chooseRun(run.id); setSelected(run) }
    } catch (err) { setError(errorMessage(err)) }
    finally { setPending(false) }
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (Object.values(config).some(value => typeof value === 'number' && !Number.isFinite(value))) { setError('请填写有效的数值参数。'); return }
    void perform(() => fpvApi.create(config))
  }
  function submitImport(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!referenceFile || !estimateFile) { setError('请选择参考轨迹和估计轨迹两个文件。'); return }
    if (referenceFile.size > 1_500_000 || estimateFile.size > 1_500_000 || referenceFile.size + estimateFile.size > 2 * 1024 * 1024) { setError('首版每个轨迹文件不超过 1.5 MB、合计不超过 2 MB。请先截取需要评价的区间。'); return }
    void perform(async () => {
      const [referenceText, estimateText] = await Promise.all([referenceFile.text(), estimateFile.text()])
      return fpvApi.importEvaluation({ name: importName.trim() || '导入轨迹评价', referenceText, estimateText, alignment, maxDiffS: 0.02, failureThresholdM: config.failureThresholdM })
    })
  }
  function seek(index: number) { setCursor(index); setPlaying(false); playbackTime.current = samples[index]?.t || 0 }
  function togglePlayback() {
    if (!playing) {
      playbackTime.current = sample?.t || 0
      if (samples.length > 1 && playbackTime.current >= samples[samples.length - 1].t) { playbackTime.current = samples[0].t; setCursor(0) }
    }
    setPlaying(value => !value)
  }
  const fields: { key: keyof Pick<FpvConfig, 'durationS' | 'seed' | 'positionNoiseM' | 'accelNoiseMps2' | 'accelBiasMps2' | 'failureThresholdM'>; label: string; min: number; max: number; step: number; unit?: string }[] = [
    { key: 'durationS', label: '实验时长', min: 10, max: 90, step: 1, unit: 's' }, { key: 'seed', label: '随机种子', min: 0, max: 2147483647, step: 1 },
    { key: 'positionNoiseM', label: '位置噪声', min: 0, max: 2, step: 0.05, unit: 'm' }, { key: 'accelNoiseMps2', label: '加速度噪声', min: 0, max: 1, step: 0.05, unit: 'm/s²' },
    { key: 'accelBiasMps2', label: '加速度偏置', min: 0, max: 0.5, step: 0.01, unit: 'm/s²' }, { key: 'failureThresholdM', label: '超差阈值', min: 0.1, max: 10, step: 0.1, unit: 'm' },
  ]

  return <div className="fpv-lab">
    <a href="#fpv-workspace" className="fpv-skip">跳转到实验工作区</a>
    <header className="fpv-topbar"><div className="fpv-brand"><span className="fpv-brand-mark" aria-hidden="true"><FlaskConical size={21} /></span><strong>FPV LAB</strong><span className="fpv-brand-divider" /><span>算法实验工作台</span></div><div className="fpv-header-actions"><span className={`fpv-connection ${connected ? 'is-connected' : ''}`}><i />{connected ? '实验服务在线' : '等待实验服务'}</span><Link to="/mission-control"><ArrowLeft size={14} />AUTMS</Link></div></header>
    <main id="fpv-workspace" className="fpv-workspace">
      <div className="fpv-page-heading"><div><p className="fpv-eyebrow">STATE ESTIMATION / EXPERIMENTS</p><h1>定位退化与故障复盘</h1><p>运行合成传感器实验，或导入实际轨迹评价。按数据来源区分结果，保留每次实验的配置。</p></div><button className="fpv-icon-button" type="button" onClick={() => void refresh()} aria-label="刷新服务与运行记录"><RefreshCw size={17} /></button></div>
      {error && <div className="fpv-error" role="alert"><div><strong>{connected ? '操作未完成' : '实验服务暂不可用'}</strong><p>{error}{!connected ? ' · 请使用 FPV 专用启动入口启动本地实验服务。' : ''}</p></div><button type="button" onClick={() => void refresh()}>重新连接</button></div>}
      <div className="fpv-layout">
        <aside className="fpv-sidebar"><form onSubmit={submit}>
          <div className="fpv-section-title"><h2>配置实验</h2><span>01</span></div>
          <label className="fpv-field"><span>轨迹模板</span><select value={config.templateId} onChange={event => change('templateId', event.target.value as FpvConfig['templateId'])}>{(catalog?.templates || [{ id: 'slalom', name: '连续转弯' }, { id: 'figure8', name: '八字轨迹' }]).map(item => <option value={item.id} key={item.id}>{item.name}</option>)}</select></label>
          <label className="fpv-field"><span>估计方法</span><select value={config.algorithm} onChange={event => change('algorithm', event.target.value as FpvConfig['algorithm'])}>{(catalog?.algorithms || Object.entries(algorithmNames).map(([id, name]) => ({ id, name }))).map(item => <option value={item.id} key={item.id}>{item.name}</option>)}</select></label>
          <p className="fpv-field-help">直接更新将迟到的位置用于当前时刻；回溯更新按采集时刻校正后再传播。</p>
          <div className="fpv-form-pair">{fields.slice(0, 2).map(field => <label className="fpv-field" key={field.key}><span>{field.label}{field.unit ? ` / ${field.unit}` : ''}</span><input required type="number" min={field.min} max={field.max} step={field.step} value={Number.isNaN(config[field.key]) ? '' : config[field.key]} onChange={event => change(field.key, event.target.valueAsNumber)} /></label>)}</div>
          <div className="fpv-form-divider" /><h3>观测条件</h3>
          <label className="fpv-field fpv-slider"><span>位置观测延迟 <strong>{config.delayMs} ms</strong></span><input type="range" min="0" max="600" step="20" value={config.delayMs} onChange={event => change('delayMs', Number(event.target.value))} /><small><span>0</span><span>600 ms</span></small></label>
          <label className="fpv-field fpv-slider"><span>随机丢测 <strong>{Math.round(config.dropoutRate * 100)}%</strong></span><input type="range" min="0" max="70" step="5" value={config.dropoutRate * 100} onChange={event => change('dropoutRate', Number(event.target.value) / 100)} /><small><span>0</span><span>70%</span></small></label>
          <div className="fpv-form-pair">{fields.slice(2).map(field => <label className="fpv-field" key={field.key}><span>{field.label} / {field.unit}</span><input required type="number" min={field.min} max={field.max} step={field.step} value={Number.isNaN(config[field.key]) ? '' : config[field.key]} onChange={event => change(field.key, event.target.valueAsNumber)} /></label>)}</div>
          <label className="fpv-check"><input type="checkbox" checked={config.blackout} onChange={event => change('blackout', event.target.checked)} /><span>增加连续位置观测中断</span></label>
          <button type="submit" className="fpv-primary" disabled={pending || !connected}><Play size={16} fill="currentColor" />{pending ? '正在提交…' : '运行实验'}<ArrowRight size={16} /></button>
          <button type="button" className="fpv-reset" onClick={() => setConfig({ ...defaults })} disabled={pending}><RotateCcw size={13} />恢复默认参数</button>
        </form><div className="fpv-scope"><h3>本版实验范围</h3><p>合成位置与加速度观测，用于研究延迟和丢测。不是图像定位或真实飞行结果。</p></div>
          <details className="fpv-import"><summary>导入轨迹评价</summary><form onSubmit={submitImport}>
            <p className="fpv-field-help">提供参考与估计轨迹。支持 t、x、y、z CSV 或 TUM 文本；秒、米，统一坐标系。导入不运行视觉定位器。</p>
            <label className="fpv-field"><span>评价名称</span><input required maxLength={80} value={importName} onChange={event => setImportName(event.target.value)} /></label>
            <label className="fpv-field"><span>参考轨迹</span><input required type="file" accept=".csv,.txt,.tum" onChange={event => setReferenceFile(event.target.files?.[0] || null)} /></label>
            <label className="fpv-field"><span>估计轨迹</span><input required type="file" accept=".csv,.txt,.tum" onChange={event => setEstimateFile(event.target.files?.[0] || null)} /></label>
            <label className="fpv-field"><span>轨迹对齐</span><select value={alignment} onChange={event => setAlignment(event.target.value as 'none' | 'se3')}><option value="none">不对齐 · 使用原坐标</option><option value="se3">SE(3) 刚体对齐 · 不缩放</option></select></label>
            <p className="fpv-field-help">时间关联容差 20 ms；超差阈值沿用上方配置。文件合计不超过 2 MB，缺少关联点的时间段不算作零误差。</p>
            <button type="submit" disabled={pending || !connected}>{pending ? '正在提交…' : '评价导入轨迹'}</button>
          </form></details>
          <FpvDatasetPreview />
        </aside>

        <section className="fpv-main">
          <div className="fpv-plot-heading"><div><div className="fpv-section-title"><h2>轨迹与误差</h2><span>02</span></div><p>{selected ? `${runTemplate(selected)} · ${runAlgorithm(selected)} · ${runSeed(selected)}` : '尚未选择运行'}</p></div>{selected && <span className={`fpv-state fpv-state--${selected.state}`}>{stateNames[selected.state]}</span>}</div>
          {selected && active(selected) && <div className="fpv-progress" role="status"><progress max="1" value={selected.progress} /><span>计算中 {Math.round(selected.progress * 100)}%</span><button type="button" disabled={pending} onClick={() => void perform(() => fpvApi.cancel(selected.id))}><Square size={12} />取消</button></div>}
          {selected?.error && <p className="fpv-inline-error">{selected.error}</p>}
          <div className="fpv-plot-legend"><span><i className="is-reference" />参考轨迹</span><span><i />当前估计</span>{shownComparison && <span><i className="is-comparison" />比较运行</span>}<span className="fpv-legend-right">{selected?.sourceKind === 'imported_trajectory' ? '坐标约定沿用输入' : '局部坐标 / z 向上'}</span></div>
          <TraceView samples={samples} compare={shownComparison?.result?.samples} cursor={cursor} />
          {samples.length > 0 && <>
            <div className="fpv-playback"><button type="button" className="fpv-icon-button" onClick={togglePlayback} aria-label={playing ? '暂停回放' : '播放回放'}>{playing ? <Pause size={17} /> : <Play size={17} />}</button><label><span className="fpv-sr-only">回放时间</span><input type="range" min={samples[0].t} max={samples[samples.length - 1].t} step="0.01" value={sample?.t || 0} onChange={event => seek(nearestTimeIndex(samples, Number(event.target.value)))} /></label><time>{number(sample?.t, 1)} <span>/ {number(samples[samples.length - 1].t, 1)} s</span></time></div>
            <div className="fpv-current-values"><span>当前误差<strong>{number(sample?.errorM)} m</strong></span><span>参考速度<strong>{number(sample?.speedMps, 1)} m/s</strong></span><span>观测年龄<strong>{number(sample?.measurementAgeMs, 0)} ms</strong></span><span>{selected?.sourceKind === 'imported_trajectory' ? '当前轨迹样本' : '当前位置观测'}<strong>{selected?.sourceKind === 'imported_trajectory' ? '已关联' : sample?.observed ? '已接收' : '无新观测'}</strong></span></div>
            {selected && <ErrorView run={selected} compare={shownComparison} cursor={cursor} onSeek={seek} />}
          </>}
          <div className="fpv-compare-heading"><div className="fpv-section-title"><h2>结果比较</h2><span>03</span></div><div className="fpv-compare-actions">{selected?.state === 'completed' && <>{syntheticConfig(selected.config) && <button type="button" disabled={pending || !connected} onClick={() => { const cfg = selected.config; if (syntheticConfig(cfg)) void perform(() => fpvApi.create({ ...cfg, algorithm: cfg.algorithm === 'naive' ? 'timestamp_replay' : 'naive' }), true) }}>运行另一算法 · 同条件</button>}<a href={fpvApi.exportUrl(selected.id)} download><Download size={14} />导出实验包</a></>}</div></div>
          {selected?.result ? <>
            <div className="fpv-comparison-select"><label htmlFor="fpv-compare-select">比较运行</label><select id="fpv-compare-select" value={compareId} onChange={event => { setCompareId(event.target.value); setComparison(null) }}><option value="">不比较</option>{runs.filter(run => run.id !== selected.id && run.sourceKind === selected.sourceKind && (run.state === 'completed' || run.id === compareId)).map(run => <option key={run.id} value={run.id}>{runAlgorithm(run)} · {formatTime(run.createdAt)} · {stateNames[run.state]}</option>)}</select></div>
            {active(comparison) && <p className="fpv-comparison-note" role="status">比较实验正在计算，完成后自动载入结果。</p>}
            {comparison?.result && <p className={`fpv-comparison-note ${fairComparison ? 'is-matched' : 'is-unmatched'}`}>{fairComparison ? <><Check size={14} />输入数据指纹与超差阈值一致，可比较相同输入下的表现。</> : '两次运行的数据或超差阈值不同，下面仅并列展示，不作同条件比较。'}</p>}
            <div className="fpv-metric-table-wrap"><table className="fpv-metric-table"><thead><tr><th>指标</th><th>{runAlgorithm(selected)}</th>{comparison?.result && <th>{runAlgorithm(comparison)}</th>}</tr></thead><tbody>{metricRows.map(row => <tr key={row.key}><th>{row.label}</th><td>{number((selected.result!.metrics[row.key] ?? null) === null ? null : Number(selected.result!.metrics[row.key]) * (row.scale || 1), row.digits)} <span>{row.unit}</span></td>{comparison?.result && <td>{number((comparison.result.metrics[row.key] ?? null) === null ? null : Number(comparison.result.metrics[row.key]) * (row.scale || 1), row.digits)} <span>{row.unit}</span></td>}</tr>)}</tbody></table></div>
            <p className="fpv-field-help">{selected.sourceKind === 'imported_trajectory' ? '误差按已关联的三维样本计算，缺失区间不填零。' : '指标来自完整三维序列。'}超差阈值：{number(selected.config.failureThresholdM, 1)} m；已恢复片段均时不含未恢复片段。误差图按区间极值抽样，计算耗时是本机测量值。</p>
            {selected.result.association && <div className="fpv-association" aria-label="轨迹关联覆盖"><span>关联样本<strong>{number(numericAssociation(selected.result.association.matchedCount), 0)} / {number(numericAssociation(selected.result.association.estimateCount), 0)}</strong></span><span>估计覆盖率<strong>{number(numericAssociation(selected.result.association.estimateCoverage) === null ? null : Number(selected.result.association.estimateCoverage) * 100, 1)}%</strong></span><span>有效评价时长<strong>{number(numericAssociation(selected.result.association.evaluatedDurationS))} s</strong></span><span>时间缺口<strong>{number(numericAssociation(selected.result.association.gapCount), 0)}</strong></span></div>}
          </> : <p className="fpv-section-empty">实验完成后显示误差、超差时长与更新耗时。可用相同观测对照另一种估计方法。</p>}
          {selected?.result && <details className="fpv-details"><summary>数据来源与复现信息</summary><dl><div><dt>数据来源</dt><dd>{selected.result.sourceLabel}</dd></div><div><dt>运行编号</dt><dd>{selected.id}</dd></div><div><dt>观测指纹</dt><dd><code>{selected.result.observationDigest}</code></dd></div><div><dt>计算引擎</dt><dd>{selected.result.engineVersion}</dd></div></dl>{selected.result.association && <pre>{JSON.stringify(selected.result.association, null, 2)}</pre>}{selected.result.limitations.map((line, index) => <p key={index}>{line}</p>)}</details>}
        </section>

        <aside className="fpv-inspector"><section><div className="fpv-section-title"><h2>失败片段</h2><span>{selected?.result?.failureWindows.length ?? '—'}</span></div><p className="fpv-field-help">点击定位超差区间，结合观测和误差复盘。</p>{selected?.result ? selected.result.failureWindows.length ? <div className="fpv-failures">{selected.result.failureWindows.map((window, index) => <button type="button" key={index} onClick={() => seek(Math.max(0, samples.findIndex(point => point.t >= window.startS)))}><span className="fpv-failure-index">{String(index + 1).padStart(2, '0')}</span><span><strong>{number(window.startS, 1)}–{number(window.endS, 1)} s</strong><small>峰值 {number(window.peakErrorM)} m</small></span><ChevronRight size={14} /></button>)}</div> : <div className="fpv-no-failure"><Check size={16} /><span>本次未出现超阈值片段。</span></div> : <p className="fpv-section-empty">尚无计算结果。</p>}</section>
          <section className="fpv-run-history"><div className="fpv-section-title"><h2>运行记录</h2><span>{runs.length}</span></div><p className="fpv-field-help">结果保存在本地，刷新后可继续查看。</p>{runs.length ? <div className="fpv-run-list">{runs.map(run => <button type="button" key={run.id} aria-pressed={selectedId === run.id} onClick={() => chooseRun(run.id)}><span className="fpv-run-list-top"><strong>{runTemplate(run)}</strong><span className={`fpv-state fpv-state--${run.state}`}>{stateNames[run.state]}</span></span><span>{runAlgorithm(run)}</span><small>{formatTime(run.createdAt)} · {runSeed(run)}</small></button>)}</div> : <p className="fpv-section-empty">运行第一个实验后，这里会保留记录。</p>}{selected && <button type="button" className="fpv-repeat" disabled={pending || !connected || active(selected)} onClick={() => { if (syntheticConfig(selected.config)) setConfig({ ...selected.config }); void perform(() => fpvApi.repeat(selected.id)) }}><RotateCcw size={14} />按选中配置重跑</button>}</section>
        </aside>
      </div>
      <footer className="fpv-footer"><span>FPV LAB / v0.1</span><span>本地计算 · 实验配置与结果可导出</span></footer>
    </main>
  </div>
}
