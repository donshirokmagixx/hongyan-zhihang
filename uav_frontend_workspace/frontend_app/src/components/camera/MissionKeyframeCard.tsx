import { Camera, Sparkles } from 'lucide-react'
import type { DemoCameraFrame } from '@/types/demoCamera'

interface MissionKeyframeCardProps {
  frame: DemoCameraFrame | null
  currentTaskTitle: string
  strategyLabel: string
}

function buildImageSrc(frame: DemoCameraFrame | null) {
  if (!frame?.imageBase64) {
    return null
  }

  return `data:${frame.mimeType};base64,${frame.imageBase64}`
}

export function MissionKeyframeCard({
  frame,
  currentTaskTitle,
  strategyLabel,
}: MissionKeyframeCardProps) {
  const imageSrc = buildImageSrc(frame)

  return (
    <section className="surface-card mission-keyframe-card">
      <div className="panel-headline">
        <div>
          <p className="panel-eyebrow">Keyframe / 执行关键帧</p>
          <h2>任务现场截图</h2>
        </div>
        <span className="panel-meta">任务截图</span>
      </div>

      <div className="mission-keyframe-card__frame">
        {imageSrc ? (
          <img alt="任务关键帧截图" src={imageSrc} />
        ) : (
          <div className="mission-keyframe-card__empty">
            <Camera size={18} />
            <strong>当前还没有可用关键帧</strong>
            <p>启动任务演示后，系统会自动把实时视角中的关键帧同步到复盘页。</p>
          </div>
        )}
      </div>

      <div className="mission-keyframe-card__meta">
        <div>
          <span>任务目标</span>
          <strong>{currentTaskTitle}</strong>
        </div>
        <div>
          <span>执行链路</span>
          <strong>{strategyLabel}</strong>
        </div>
        <div>
          <span>
            <Sparkles size={14} />
            AI 说明
          </span>
          <strong>该截图与 AI 总结一起用于还原当次任务现场。</strong>
        </div>
      </div>
    </section>
  )
}
