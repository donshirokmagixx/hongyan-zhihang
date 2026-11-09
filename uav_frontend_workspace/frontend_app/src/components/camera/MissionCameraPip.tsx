import { Expand, Radio, VideoOff } from 'lucide-react'
import type { DemoCameraFrame } from '@/types/demoCamera'

interface MissionCameraPipProps {
  frame: DemoCameraFrame | null
  currentTaskTitle: string
  strategyLabel: string
  onExpand: () => void
}

function buildImageSrc(frame: DemoCameraFrame | null) {
  if (!frame?.imageBase64) {
    return null
  }

  return `data:${frame.mimeType};base64,${frame.imageBase64}`
}

export function MissionCameraPip({
  frame,
  currentTaskTitle,
  strategyLabel,
  onExpand,
}: MissionCameraPipProps) {
  const imageSrc = buildImageSrc(frame)
  const isLive = frame?.state === 'live' && Boolean(imageSrc)

  return (
    <aside className="mission-camera-pip">
      <div className="mission-camera-pip__head">
        <div>
          <span>Live View</span>
          <strong>AirSim 实时相机</strong>
        </div>
        <button onClick={onExpand} type="button">
          <Expand size={15} />
          放大
        </button>
      </div>

      <div className="mission-camera-pip__viewport">
        {imageSrc ? (
          <img alt="AirSim 实时相机画面" src={imageSrc} />
        ) : (
          <div className="mission-camera-pip__empty">
            <VideoOff size={18} />
            <span>{frame?.note ?? '等待城市场景视图接入'}</span>
          </div>
        )}
      </div>

      <div className="mission-camera-pip__meta">
        <span>
          <Radio size={14} />
          {isLive ? '实时画面' : '待接入'}
        </span>
        <strong>{currentTaskTitle}</strong>
        <small>{strategyLabel}</small>
      </div>
    </aside>
  )
}

