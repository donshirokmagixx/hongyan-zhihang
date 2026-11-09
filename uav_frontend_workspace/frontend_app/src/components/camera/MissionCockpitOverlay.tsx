import { Maximize2, Radio, X } from 'lucide-react'
import { createPortal } from 'react-dom'
import type { DemoCameraFrame } from '@/types/demoCamera'

interface MissionCockpitOverlayProps {
  open: boolean
  frame: DemoCameraFrame | null
  strategyLabel: string
  currentTaskTitle: string
  executionLabel: string
  onClose: () => void
}

function buildImageSrc(frame: DemoCameraFrame | null) {
  if (!frame?.imageBase64) {
    return null
  }

  return `data:${frame.mimeType};base64,${frame.imageBase64}`
}

export function MissionCockpitOverlay({
  open,
  frame,
  strategyLabel,
  currentTaskTitle,
  executionLabel,
  onClose,
}: MissionCockpitOverlayProps) {
  if (!open) {
    return null
  }

  const imageSrc = buildImageSrc(frame)

  return createPortal(
    <div className="cockpit-overlay" role="dialog" aria-modal="true" aria-label="实时 cockpit 视图">
      <div className="cockpit-overlay__backdrop" onClick={onClose} />
      <div className="cockpit-overlay__panel">
        <div className="cockpit-overlay__head">
          <div>
            <span>Mission Cockpit</span>
            <strong>AirSim 实时任务视角</strong>
          </div>
          <button onClick={onClose} type="button">
            <X size={18} />
            关闭
          </button>
        </div>

        <div className="cockpit-overlay__viewport">
          {imageSrc ? (
            <img alt="AirSim cockpit 视图" src={imageSrc} />
          ) : (
            <div className="cockpit-overlay__empty">
              <Maximize2 size={20} />
              <strong>实时相机正在等待画面</strong>
              <p>{frame?.note ?? '请先打开城市场景并启动任务，系统会自动接入实时视角。'}</p>
            </div>
          )}
        </div>

        <div className="cockpit-overlay__hud">
          <article>
            <span>执行模式</span>
            <strong>{strategyLabel}</strong>
          </article>
          <article>
            <span>当前任务</span>
            <strong>{currentTaskTitle}</strong>
          </article>
          <article>
            <span>执行状态</span>
            <strong>{executionLabel}</strong>
          </article>
          <article>
            <span>
              <Radio size={14} />
              实时链路
            </span>
            <strong>{frame?.state === 'live' ? '相机已同步' : '等待画面'}</strong>
          </article>
        </div>
      </div>
    </div>,
    document.body,
  )
}

