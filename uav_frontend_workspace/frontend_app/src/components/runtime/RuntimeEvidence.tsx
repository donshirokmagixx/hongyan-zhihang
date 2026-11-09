import { useState } from 'react'
import { ChevronRight } from 'lucide-react'
import type { ObservationPacket, PerceptionPacket } from '@/types/runView'
import { DetailDrawer } from '@/components/ui/DetailDrawer'
import { ImageLightbox } from '@/components/ui/ImageLightbox'

interface RuntimeEvidenceProps {
  missionId: string
  observation?: ObservationPacket
  analyses: PerceptionPacket[]
}

/** A diagnostic is rendered only on its own source image, never on a neighbouring frame. */
export function RuntimeEvidence({ missionId, observation, analyses }: RuntimeEvidenceProps) {
  if (!observation) return <div className="runtime-empty"><strong>当前选择没有可展示的真实观测</strong><p>请核对观测是否已采集，以及对应记录是否可用。</p></div>
  if (observation.missionId !== missionId) return <div className="runtime-empty" role="status"><strong>观测不属于当前任务</strong><p>未展示原图与候选，请重新核查任务记录关联。</p></div>
  return <RuntimeEvidenceFrame key={`${missionId}:${observation.observationId}`} missionId={missionId} observation={observation} analyses={analyses} />
}

function RuntimeEvidenceFrame({ missionId, observation, analyses }: RuntimeEvidenceProps & { observation: ObservationPacket }) {
  const [overlayFor, setOverlayFor] = useState('')
  const [failedImage, setFailedImage] = useState('')
  const [detailsOpen, setDetailsOpen] = useState(false)
  const [imageOpen, setImageOpen] = useState(false)

  const compatible = analyses.filter(packet => packet.missionId === missionId &&
    packet.runId === observation.runId && packet.observationId === observation.observationId &&
    Boolean(observation.sha256) && packet.sourceImageSha256 === observation.sha256)
  const detector = compatible.findLast(packet => packet.backend === 'grounding_dino')
  const clip = compatible.findLast(packet => packet.backend === 'openclip')
  const geometry = compatible.findLast(packet => packet.backend === 'geometry')
  const imageUrl = `/api/runtime/missions/${encodeURIComponent(missionId)}/observations/${encodeURIComponent(observation.observationId)}/image`
  const imageFailed = failedImage === imageUrl
  const width = observation.intrinsics.width
  const height = observation.intrinsics.height
  const validSize = Number.isFinite(width) && Number.isFinite(height) && width > 0 && height > 0
  const detectionSizeMatches = validSize && detector?.sourceImageSize?.width === width && detector.sourceImageSize.height === height
  const detections = (detector?.detections || []).filter(item => item.box.length === 4 &&
    item.box.every(Number.isFinite) && Number.isFinite(item.score) && item.box[2] > item.box[0] && item.box[3] > item.box[1])
  const overlayKey = `${observation.observationId}:${String(detector?.perceptionId || detector?.artifactSha256 || '')}`
  const showOverlay = overlayFor === overlayKey && detectionSizeMatches && !imageFailed
  const imageAlt = `观测 ${observation.observationId} 的真实相机图像`

  return <div className="runtime-evidence">
    <div className="runtime-evidence__toolbar">
      <span>原始 RGB · {validSize ? `${width} × ${height}` : '分辨率未记录'}</span>
      <div className="runtime-evidence__actions">
        <button type="button" disabled={imageFailed} onClick={() => setImageOpen(true)} aria-haspopup="dialog">放大原图</button>
        <button type="button" disabled={!detectionSizeMatches || !detections.length || imageFailed}
          aria-pressed={showOverlay} onClick={() => setOverlayFor(showOverlay ? '' : overlayKey)}>
          {showOverlay ? '收起候选框' : '显示对应候选框'}
        </button>
      </div>
    </div>
    <figure>
      {imageFailed ? <div className="runtime-empty" role="status"><strong>原始图像暂不可读取</strong><p>工件可能缺失、完整性校验未通过，或服务离线。本页保留记录，不替换其他观测。</p><button type="button" className="runtime-button" onClick={() => setFailedImage('')}>重新读取原图</button></div> :
        <div className="runtime-evidence__image" style={validSize ? { aspectRatio: `${width} / ${height}` } : undefined}>
          <img key={imageUrl} src={imageUrl} alt={imageAlt}
            onError={() => setFailedImage(imageUrl)} />
          {showOverlay && <svg viewBox={`0 0 ${width} ${height}`} aria-label="当前原图对应的未核验模型候选框" role="img">
            {detections.map((item, index) => <g key={index}>
              <rect x={Math.max(0, item.box[0])} y={Math.max(0, item.box[1])}
                width={Math.max(0, Math.min(width, item.box[2]) - Math.max(0, item.box[0]))}
                height={Math.max(0, Math.min(height, item.box[3]) - Math.max(0, item.box[1]))} />
              <text x={Math.max(4, Math.min(width - 100, item.box[0]))} y={Math.max(18, Math.min(height - 4, item.box[1] - 5))}>
                {item.label} {item.score.toFixed(2)}
              </text>
            </g>)}
          </svg>}
        </div>}
      <figcaption><code>{observation.observationId}</code> · {observation.sourceMode === 'airsim_live' ? 'AirSim 实际采集' : String(observation.sourceMode || '来源未记录')}</figcaption>
    </figure>

    {compatible.length === 0 && <p className="runtime-note">此观测没有可绑定的分析记录。目标身份与取证结果保持未确认。</p>}
    {clip && <details className="runtime-evidence__analysis">
      <summary>描述候选排序<span>{clip.rankedTextCandidates?.length ? `${clip.rankedTextCandidates.length} 项` : '已保存特征'}</span></summary>
      <p className="runtime-note">OpenCLIP 余弦相似度，未经完成判定校准。</p>
      {clip.rankedTextCandidates?.length ? <ol className="runtime-score-list">{clip.rankedTextCandidates.map((item, index) => <li key={index}><span>{item.text}</span><code>{Number.isFinite(item.cosineSimilarity) ? item.cosineSimilarity.toFixed(4) : '未记录'}</code></li>)}</ol> : <p className="runtime-note">已保存 {clip.featureDimension ?? '未知维数'} 维特征；未保存文本候选排名。</p>}
    </details>}
    {detector && <details className="runtime-evidence__analysis">
      <summary>开放词汇检测候选<span>{detections.length} 个区域</span></summary>
      <p className="runtime-note">{detections.length ? `${detections.length} 个候选区域；模型分数未经校准，不代表巡检成功概率。` : '当前提示未检出候选；尚不能据此认定目标不存在。'}</p>
      {!detectionSizeMatches && <p className="runtime-note">检测结果未提供与原图一致的尺寸，候选框暂不叠加。</p>}
      {detections.length > 0 && <ul className="runtime-score-list">{detections.map((item, index) => <li key={index}><span>{item.label}</span><code>{item.score.toFixed(3)}</code></li>)}</ul>}
    </details>}
    {compatible.length > 0 && <p className="runtime-note">以上为当前原图的模型候选，目标与取证结果仍待核验。</p>}

    <button type="button" className="runtime-evidence__detail-trigger" aria-haspopup="dialog" onClick={() => setDetailsOpen(true)}>观测详情与分析来源<ChevronRight size={15} aria-hidden="true" /></button>
    <DetailDrawer open={detailsOpen} onClose={() => setDetailsOpen(false)} title="观测详情" description="时间、几何和分析工件均绑定当前原始观测。">
      <div className="runtime-evidence__technical">
      <section><h3>采集与几何</h3>
      <dl className="runtime-facts runtime-facts--compact">
        <div><dt>观测 ID</dt><dd><code>{observation.observationId}</code></dd></div>
        <div><dt>运行 ID</dt><dd><code>{observation.runId}</code></dd></div>
        <div><dt>传感器时间（ns）</dt><dd><code>{String(observation.sensorTimestampNs ?? '未记录')}</code></dd></div>
        <div><dt>RGB／深度时间差</dt><dd>{Number.isFinite(observation.sensorSkewNs) ? `${(observation.sensorSkewNs / 1_000_000).toFixed(2)} ms` : '未记录'}</dd></div>
        <div><dt>深度工件</dt><dd>{observation.depthRef ? '已记录深度引用' : '未记录可用深度引用'}</dd></div>
        <div><dt>输入几何检查</dt><dd>{observation.geometryInputCheck ? (observation.geometryInputCheck.eligible ? '一致性通过，尚未实测标定' : observation.geometryInputCheck.reasons.join('、') || '未通过') : '未记录'}</dd></div>
        <div><dt>相机位姿来源</dt><dd>{observation.poseSource || '未记录'} · {observation.frame || '坐标系未记录'}</dd></div>
        <div><dt>机体估计（采集前／后）</dt><dd>{observation.bodyEstimateBefore?.available ? '已记录' : '未记录或不可用'}／{observation.bodyEstimateAfter?.available ? '已记录' : '未记录或不可用'}</dd></div>
        {observation.bodyEstimateAfter?.available && <div><dt>机体与图像时间差</dt><dd>{Number.isFinite(observation.bodyEstimateAfter.timestampDeltaToRgbNs) ? `${(observation.bodyEstimateAfter.timestampDeltaToRgbNs! / 1_000_000).toFixed(2)} ms` : '未记录'} · 分别读取，未同步</dd></div>}
        <div><dt>机体—相机外参</dt><dd>{observation.cameraExtrinsics?.state === 'unknown' ? '尚未实测标定' : '未记录标定依据'}</dd></div>
      </dl>
      {geometry?.diagnosticWorldPointNed && <p className="runtime-note">几何诊断采样点 NED（m）：{Object.values(geometry.diagnosticWorldPointNed).map(value => value.toFixed(2)).join('，')}。此采样点不构成目标关系核验。</p>}
      </section>
      <section><h3>原始工件</h3><dl className="runtime-facts runtime-facts--compact">
        <div><dt>图像 SHA-256</dt><dd><code>{observation.sha256 || '未记录'}</code></dd></div>
        <div><dt>图像引用</dt><dd><code>{observation.imageRef || '未记录'}</code></dd></div>
        <div><dt>深度引用</dt><dd><code>{observation.depthRef || '未记录'}</code></dd></div>
      </dl></section>
      <section><h3>分析来源</h3>
      {compatible.length === 0 && <p className="runtime-note">未记录与当前原图完整性一致的分析工件。</p>}
      {compatible.map((packet, index) => <article className="runtime-artifact" key={String(packet.perceptionId || index)}>
        <strong>{packet.backend}</strong><p>{packet.encoderVersion || '无编码器版本'} · {Number.isFinite(packet.elapsedMs) ? `${Math.round(packet.elapsedMs)} ms` : '耗时未记录'} · {packet.mode === 'historical' ? '历史观测诊断' : String(packet.mode || '模式未记录')}{packet.expired === true && ' · 结果已过期'}</p>
        <code>{packet.artifactRef || '未记录分析工件引用'}</code>
        <code>{packet.artifactSha256 || '未记录分析工件哈希'}</code>
      </article>)}
      </section>
      </div>
    </DetailDrawer>
    <ImageLightbox open={imageOpen} onClose={() => setImageOpen(false)} src={imageUrl} alt={imageAlt}
      caption={`${observation.observationId} · 原始 RGB；未叠加候选框`} />
  </div>
}
