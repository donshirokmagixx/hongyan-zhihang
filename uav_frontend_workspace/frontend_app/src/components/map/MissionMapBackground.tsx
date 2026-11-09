import { useId } from 'react'
import type { MissionMapBackgroundResource } from './mapBackgrounds'

interface MissionMapBackgroundProps {
  resource: MissionMapBackgroundResource
}

export function MissionMapBackground({ resource }: MissionMapBackgroundProps) {
  const baseId = useId().replace(/:/g, '')
  const shadeId = `${baseId}-shade`
  const vignetteId = `${baseId}-vignette`

  return (
    <svg
      aria-hidden="true"
      className="map-panel__background-layer"
      preserveAspectRatio="none"
      viewBox="0 0 100 100"
    >
      <defs>
        <linearGradient id={shadeId} x1="0%" x2="0%" y1="0%" y2="100%">
          <stop offset="0%" stopColor="#08111a" stopOpacity="0.16" />
          <stop offset="55%" stopColor="#08111a" stopOpacity="0.08" />
          <stop offset="100%" stopColor="#03070c" stopOpacity="0.26" />
        </linearGradient>
        <radialGradient id={vignetteId} cx="50%" cy="46%" r="68%">
          <stop offset="0%" stopColor="#0b1520" stopOpacity="0" />
          <stop offset="72%" stopColor="#0b1520" stopOpacity="0.08" />
          <stop offset="100%" stopColor="#03070c" stopOpacity="0.2" />
        </radialGradient>
      </defs>

      <image
        className="map-panel__background-image"
        height="100"
        href={resource.src}
        preserveAspectRatio={resource.imagePreserveAspectRatio ?? 'xMidYMid slice'}
        width="100"
        x="0"
        y="0"
      />
      <rect
        className="map-panel__background-overlay map-panel__background-overlay--shade"
        fill={`url(#${shadeId})`}
        height="100"
        width="100"
        x="0"
        y="0"
      />
      <rect
        className="map-panel__background-overlay map-panel__background-overlay--vignette"
        fill={`url(#${vignetteId})`}
        height="100"
        width="100"
        x="0"
        y="0"
      />
    </svg>
  )
}
