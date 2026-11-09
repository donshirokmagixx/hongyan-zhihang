import { useEffect, useState } from 'react'
import clsx from 'clsx'
import { Expand, Radio, ScanLine, Waypoints } from 'lucide-react'
import { MissionCockpitOverlay } from '@/components/camera/MissionCockpitOverlay'
import { RouteRoleLegend } from '@/components/innovation/RouteRoleLegend'
import { subscribeDemoCameraFeed } from '@/services/demoApi'
import { useMissionStore } from '@/stores/missionStore'
import type { DemoCameraFrame, DemoCameraStreamState } from '@/types/demoCamera'
import type { GeoPoint, MissionScenario, PoiCatalog, PoiCatalogEntry } from '@/types/mission'
import { formatStrategyLabel } from '@/utils/uiText'
import { MissionMapBackground } from './MissionMapBackground'
import { getMissionMapBackground } from './mapBackgrounds'

type StageMode = 'auto' | 'live' | 'map' | 'replay'
type ResolvedStageMode = Exclude<StageMode, 'auto'>

interface MissionMapPanelProps {
  scenario: MissionScenario
  catalog: PoiCatalog
  presentation: 'live' | 'report'
  presentationMode?: boolean
  stageView?: StageMode
  onStageViewChange?: (mode: StageMode) => void
  showStageSwitcher?: boolean
}

interface Bounds {
  minX: number
  maxX: number
  minY: number
  maxY: number
}

interface PositionOptions {
  isSimpleAvoid: boolean
  presentationMode: boolean
  scene: MissionScenario['scene']
}

const CITY_ENVIRON_PRESENTATION_BOUNDS: Bounds = {
  minX: -240,
  maxX: 340,
  minY: -240,
  maxY: 240,
}

const CITY_ENVIRON_ART_DIRECTION = {
  centerX: 50,
  centerY: 50,
  scaleX: 0.82,
  scaleY: 0.84,
}

function getBounds(
  catalog: PoiCatalog,
  scenario: MissionScenario,
  presentationMode: boolean,
): Bounds {
  if (presentationMode && scenario.scene === 'CityEnviron') {
    return CITY_ENVIRON_PRESENTATION_BOUNDS
  }

  const routePoints = [
    ...scenario.route.planned,
    ...scenario.route.actual,
    scenario.route.live,
    scenario.route.start,
    scenario.route.goal,
  ]
  const xs = [
    ...catalog.formalPois.map((poi) => poi.coordXyM[0]),
    ...routePoints.map((point) => point.x),
  ]
  const ys = [
    ...catalog.formalPois.map((poi) => poi.coordXyM[1]),
    ...routePoints.map((point) => point.y),
  ]
  const padding = 36

  return {
    minX: Math.min(...xs) - padding,
    maxX: Math.max(...xs) + padding,
    minY: Math.min(...ys) - padding,
    maxY: Math.max(...ys) + padding,
  }
}

function formatPresentationPhase(phase: MissionScenario['runtime']['executionPhase']) {
  const phaseLabelMap = {
    route_locked: '路径锁定',
    monitoring: '执行监测',
    showcase: '展示中',
    planned: '待命',
    ground_ready: '地面就绪',
    takeoff: '起飞阶段',
    climb_to_cruise: '爬升至巡航',
    rl_cruise: '自主巡航',
    goal_reached: '到达目标',
    scripted_landing: '收尾阶段',
    completed: '任务完成',
  } as const

  return phaseLabelMap[phase]
}

function normalizePoint(point: GeoPoint, bounds: Bounds) {
  const width = bounds.maxX - bounds.minX || 1
  const height = bounds.maxY - bounds.minY || 1

  return {
    x: ((point.x - bounds.minX) / width) * 100,
    y: 100 - ((point.y - bounds.minY) / height) * 100,
  }
}

function applyArtDirection(
  position: { x: number; y: number },
  presentationMode: boolean,
  scene: MissionScenario['scene'],
) {
  if (!presentationMode || scene !== 'CityEnviron') {
    return position
  }

  return {
    x:
      CITY_ENVIRON_ART_DIRECTION.centerX +
      (position.x - 50) * CITY_ENVIRON_ART_DIRECTION.scaleX,
    y:
      CITY_ENVIRON_ART_DIRECTION.centerY +
      (position.y - 50) * CITY_ENVIRON_ART_DIRECTION.scaleY,
  }
}

function pointToPosition(
  point: GeoPoint,
  bounds: Bounds,
  options: PositionOptions,
) {
  if (options.isSimpleAvoid) {
    return { x: point.x, y: 100 - point.y }
  }

  return applyArtDirection(
    normalizePoint(point, bounds),
    options.presentationMode,
    options.scene,
  )
}

function pointsToPolyline(
  points: GeoPoint[],
  bounds: Bounds,
  options: PositionOptions,
) {
  return points
    .map((point) => {
      const position = pointToPosition(point, bounds, options)
      return `${position.x},${position.y}`
    })
    .join(' ')
}

function getVisiblePois(
  catalog: PoiCatalog,
  taskPoiIds: Set<string>,
  options: PositionOptions,
) {
  if (options.isSimpleAvoid) {
    return [] as PoiCatalogEntry[]
  }

  if (options.presentationMode && options.scene === 'CityEnviron') {
    return catalog.formalPois.filter((poi) => taskPoiIds.has(poi.id))
  }

  return catalog.formalPois
}

function buildImageSrc(frame: DemoCameraFrame | null) {
  if (!frame?.imageBase64) {
    return null
  }

  return `data:${frame.mimeType};base64,${frame.imageBase64}`
}

function resolveStageMode(
  presentation: 'live' | 'report',
  requestedStageView: StageMode | undefined,
  scenario: MissionScenario,
): ResolvedStageMode {
  if (presentation === 'report') {
    return 'replay'
  }

  if (!requestedStageView || requestedStageView === 'auto') {
    if (scenario.runtime.status === 'running') {
      return 'live'
    }

    if (scenario.runtime.status === 'completed' || scenario.runtime.status === 'failed') {
      return 'replay'
    }

    return 'map'
  }

  return requestedStageView
}

function renderAnchorMarker(
  point: GeoPoint,
  bounds: Bounds,
  options: PositionOptions,
  className: string,
  label: string,
  showLabel: boolean,
) {
  const position = pointToPosition(point, bounds, options)

  return (
    <g>
      <circle className={className} cx={position.x} cy={position.y} r="1.85" />
      {showLabel ? (
        <text className="map-marker__label" x={position.x} y={position.y + 0.6}>
          {label}
        </text>
      ) : null}
    </g>
  )
}

export function MissionMapPanel({
  scenario,
  catalog,
  presentation,
  presentationMode = false,
  stageView = 'auto',
  onStageViewChange,
  showStageSwitcher = false,
}: MissionMapPanelProps) {
  const storedKeyframe = useMissionStore((state) => state.reportKeyframes[scenario.id] ?? null)
  const setReportKeyframe = useMissionStore((state) => state.setReportKeyframe)
  const judgeMode = presentationMode || presentation === 'report'
  const supportsCamera = scenario.id === 'astar' || scenario.id === 'rl'
  const bounds = getBounds(catalog, scenario, judgeMode)
  const isSimpleAvoid = scenario.scene === 'SimpleAvoid'
  const options: PositionOptions = {
    isSimpleAvoid,
    presentationMode: judgeMode,
    scene: scenario.scene,
  }
  const taskPoiIds = new Set(
    scenario.parsedMission.tasks
      .map((task) => task.poiId)
      .filter((poiId): poiId is string => Boolean(poiId)),
  )
  const route = scenario.route
  const plannedPath = pointsToPolyline(route.planned, bounds, options)
  const actualPath = pointsToPolyline(route.actual, bounds, options)
  const livePosition = pointToPosition(route.live, bounds, options)
  const currentTask =
    scenario.parsedMission.tasks.find((task) => task.status === 'active') ??
    scenario.parsedMission.tasks[0]
  const backgroundResource = getMissionMapBackground(scenario.scene, judgeMode)
  const usesPresentationBackdrop = Boolean(backgroundResource)
  const visiblePois = getVisiblePois(catalog, taskPoiIds, options)
  const resolvedStage = resolveStageMode(presentation, stageView, scenario)
  const shouldStreamCamera = judgeMode && presentation === 'live' && supportsCamera
  const [cameraFrame, setCameraFrame] = useState<DemoCameraFrame | null>(storedKeyframe)
  const [cameraState, setCameraState] = useState<DemoCameraStreamState>(
    storedKeyframe?.state ?? 'idle',
  )
  const [cameraNote, setCameraNote] = useState(storedKeyframe?.note ?? '等待任务现场视角')
  const [cockpitOpen, setCockpitOpen] = useState(false)

  useEffect(() => {
    setCameraFrame(storedKeyframe)
    setCameraState(storedKeyframe?.state ?? 'idle')
    setCameraNote(storedKeyframe?.note ?? '等待任务现场视角')
  }, [scenario.id, storedKeyframe])

  useEffect(() => {
    if (!shouldStreamCamera) {
      return
    }

    setCameraState('connecting')
    setCameraNote('正在接入 AirSim 实时相机。')

    return subscribeDemoCameraFeed(
      scenario.id as 'astar' | 'rl',
      (payload) => {
        setCameraFrame(payload)
        setCameraState(payload.state)
        setCameraNote(payload.note)
        if (payload.imageBase64) {
          setReportKeyframe(scenario.id, payload)
        }
      },
      {
        onOpen: () => {
          setCameraState((previous) => (previous === 'live' ? previous : 'connecting'))
        },
        onClose: () => {
          setCameraState((previous) => (previous === 'live' ? previous : 'idle'))
        },
        onError: () => {
          setCameraState('error')
          setCameraNote('实时视角暂不可用，主舞台会继续保留当前任务信息。')
        },
      },
    )
  }, [scenario.id, setReportKeyframe, shouldStreamCamera])

  const stageTabs: Array<{ id: ResolvedStageMode; label: string; icon: typeof Radio }> = [
    { id: 'live', label: '现场视角', icon: Radio },
    { id: 'map', label: '任务地图', icon: Waypoints },
    { id: 'replay', label: '结果回放', icon: ScanLine },
  ]

  const liveImageSrc = buildImageSrc(cameraFrame)
  const liveFrameTimestamp = cameraFrame ? Date.parse(cameraFrame.timestamp) : Number.NaN
  const liveFrameIsFresh =
    !Number.isNaN(liveFrameTimestamp) && Date.now() - liveFrameTimestamp < 3500
  const hasLiveFrame =
    Boolean(liveImageSrc) &&
    cameraState === 'live' &&
    liveFrameIsFresh &&
    scenario.runtime.status === 'running'
  const autoStage: ResolvedStageMode =
    hasLiveFrame && shouldStreamCamera
      ? 'live'
      : scenario.runtime.status === 'completed' || scenario.runtime.status === 'failed'
        ? 'replay'
        : 'map'
  const displayStage: ResolvedStageMode =
    stageView === 'auto' || !stageView
      ? autoStage
      : resolvedStage === 'live' && !hasLiveFrame
        ? autoStage
        : resolvedStage
  const liveFallbackMessage =
    resolvedStage === 'live' && displayStage !== 'live'
      ? scenario.runtime.status === 'running'
        ? '实时画面仍在同步中，主舞台暂时保留任务地图。'
        : '任务尚未进入飞行阶段，主舞台当前展示任务地图或结果回放。'
      : null

  return (
    <section
      className={clsx('surface-card', 'map-panel', {
        'map-panel--report': presentation === 'report',
        'map-panel--presentation': judgeMode,
        'map-panel--stage-live': displayStage === 'live',
      })}
    >
      <div className="panel-headline">
        <div>
          <p className="panel-eyebrow">{presentation === 'report' ? '详细回放' : '主舞台'}</p>
          <h2>
            {displayStage === 'live'
              ? '实时飞行视角'
              : displayStage === 'replay'
                ? '任务结果回放'
                : '任务地图视图'}
          </h2>
        </div>

        <div className="map-panel__headline-actions">
          {showStageSwitcher ? (
            <div className="stage-switcher" role="tablist" aria-label="主舞台模式切换">
              {stageTabs.map((tab) => {
                const Icon = tab.icon

                return (
                  <button
                    key={tab.id}
                    aria-selected={displayStage === tab.id}
                    className={clsx('stage-switcher__tab', {
                      'stage-switcher__tab--active': displayStage === tab.id,
                    })}
                    onClick={() => onStageViewChange?.(tab.id)}
                    role="tab"
                    type="button"
                  >
                    <Icon size={14} />
                    {tab.label}
                  </button>
                )
              })}
            </div>
          ) : null}
          <span className="panel-meta">
            {displayStage === 'live'
              ? '现场画面'
              : displayStage === 'replay'
                ? '结果回放'
                : formatStrategyLabel(scenario.id)}
          </span>
        </div>
      </div>

      {displayStage === 'live' ? (
        <div className="stage-live-view">
          <div className="stage-live-view__chrome">
            <div className="stage-live-view__badge">
              <span>实时画面</span>
              <strong>任务现场视角</strong>
            </div>
            <button
              className="stage-live-view__expand"
              onClick={() => setCockpitOpen(true)}
              type="button"
            >
              <Expand size={15} />
              全屏
            </button>
          </div>

          <div className="stage-live-view__viewport">
            {liveImageSrc ? (
              <img alt="AirSim 实时任务视角" src={liveImageSrc} />
            ) : (
              <div className="stage-live-view__empty">
                <Radio size={18} />
                <strong>
                  {scenario.runtime.status === 'running' ? '正在同步实时画面' : '等待任务进入飞行阶段'}
                </strong>
                <p>
                  {scenario.runtime.status === 'running'
                    ? cameraNote
                    : '执行链启动后，现场视角会自动切换到飞行画面。'}
                </p>
              </div>
            )}

            <div className="stage-live-view__overlay">
              <article>
                <span>当前任务</span>
                <strong>{currentTask?.title ?? scenario.parsedMission.intent}</strong>
              </article>
              <article>
                <span>执行阶段</span>
                <strong>{formatPresentationPhase(scenario.runtime.executionPhase)}</strong>
              </article>
              <article>
                <span>当前策略</span>
                <strong>{formatStrategyLabel(scenario.id)}</strong>
              </article>
              <article>
                <span>画面状态</span>
                <strong>{cameraState === 'live' ? '已同步' : '等待就绪'}</strong>
              </article>
            </div>
          </div>
        </div>
      ) : (
        <>
          <div
            className={clsx('map-panel__frame', {
              'map-panel__frame--art-directed': usesPresentationBackdrop,
            })}
          >
            {liveFallbackMessage ? (
              <div className="map-panel__fallback-note">{liveFallbackMessage}</div>
            ) : null}
            {usesPresentationBackdrop ? <MissionMapBackground resource={backgroundResource!} /> : null}

            <svg
              aria-label={judgeMode ? '城市任务视图叠加层' : '任务地图'}
              className={clsx('map-panel__svg', {
                'map-panel__svg--overlay': usesPresentationBackdrop,
              })}
              preserveAspectRatio="none"
              role="img"
              viewBox="0 0 100 100"
            >
            <defs>
              <linearGradient id="plannedPath" x1="0%" x2="100%">
                <stop offset="0%" stopColor="#a4b4ff" />
                <stop offset="100%" stopColor="#6d7aff" />
              </linearGradient>
              <linearGradient id="actualPath" x1="0%" x2="100%">
                <stop offset="0%" stopColor="#f3d8b0" />
                <stop offset="100%" stopColor="#a4b4ff" />
              </linearGradient>
            </defs>

            {!usesPresentationBackdrop && (
              <rect x="0" y="0" width="100" height="100" rx="4" className="map-grid__bg" />
            )}

            {isSimpleAvoid && !usesPresentationBackdrop ? (
              <>
                <path d="M0 50 H100" className="map-grid__axis" />
                <path d="M50 0 V100" className="map-grid__axis" />
                {route.simpleObstacles?.map((obstacle, index) => {
                  const position = pointToPosition(obstacle, bounds, options)

                  return (
                    <g key={`${obstacle.x}-${obstacle.y}`}>
                      {index % 2 === 0 ? (
                        <rect
                          className="map-obstacle"
                          height="6.4"
                          rx="1.4"
                          width="6.4"
                          x={position.x - 3.2}
                          y={position.y - 3.2}
                        />
                      ) : (
                        <circle
                          className="map-obstacle"
                          cx={position.x}
                          cy={position.y}
                          r="3.1"
                        />
                      )}
                    </g>
                  )
                })}
              </>
            ) : !usesPresentationBackdrop ? (
              <>
                {Array.from({ length: 6 }).map((_, index) => (
                  <path
                    key={`vertical-${index}`}
                    className="map-grid__line"
                    d={`M ${12 + index * 14} 4 V 96`}
                  />
                ))}
                {Array.from({ length: 5 }).map((_, index) => (
                  <path
                    key={`horizontal-${index}`}
                    className="map-grid__line"
                    d={`M 4 ${16 + index * 16} H 96`}
                  />
                ))}
              </>
            ) : null}

            <polyline className="map-path map-path--planned" points={plannedPath} />
            <polyline className="map-path map-path--actual" points={actualPath} />
            <polyline className="map-path map-path--role-residual" points={actualPath} />

            {visiblePois.map((poi) => {
              const position = pointToPosition(
                { x: poi.coordXyM[0], y: poi.coordXyM[1] },
                bounds,
                options,
              )
              const isTaskPoint = taskPoiIds.has(poi.id)
              const isCurrentTarget = poi.id === currentTask?.poiId

              return (
                <g key={poi.id}>
                  {isCurrentTarget ? (
                    <circle className="map-poi-halo" cx={position.x} cy={position.y} r="3.1" />
                  ) : null}
                  <circle
                    className={clsx('map-poi', {
                      'map-poi--task': isTaskPoint,
                      'map-poi--active': isCurrentTarget,
                    })}
                    cx={position.x}
                    cy={position.y}
                    r={isCurrentTarget ? 1.9 : isTaskPoint ? 1.4 : 1.05}
                  />
                  {(!judgeMode || isCurrentTarget) && (
                    <text
                      className={clsx('map-poi-label', {
                        'map-poi-label--task': isTaskPoint,
                      })}
                      x={position.x + 1.9}
                      y={position.y - 1.4}
                    >
                      {poi.displayName}
                    </text>
                  )}
                </g>
              )
            })}

            {renderAnchorMarker(route.start, bounds, options, 'map-marker map-marker--start', 'S', !judgeMode)}
            {renderAnchorMarker(route.goal, bounds, options, 'map-marker map-marker--goal', 'G', !judgeMode)}

            <g>
              <circle className="map-live-ring" cx={livePosition.x} cy={livePosition.y} r="2.8" />
              <circle className="map-live-core" cx={livePosition.x} cy={livePosition.y} r="1.45" />
              <circle className="map-live" cx={livePosition.x} cy={livePosition.y} r="0.68" />
            </g>
            </svg>

            {presentation === 'report' ? <RouteRoleLegend scenario={scenario} /> : null}

            {displayStage === 'replay' || presentation === 'report' ? (
              <>
                <div className="map-panel__overlay map-panel__overlay--top-left map-panel__overlay--focus">
                  <span>当前任务</span>
                  <strong>{currentTask?.title ?? scenario.parsedMission.intent}</strong>
                </div>

                <div className="map-panel__overlay map-panel__overlay--top-right map-panel__overlay--compact">
                  <span>当前策略</span>
                  <strong>{formatStrategyLabel(scenario.id)}</strong>
                </div>

                <div className="map-panel__overlay map-panel__overlay--bottom-right map-panel__overlay--compact">
                  <span>执行结果</span>
                  <strong>
                    {scenario.id === 'rl'
                      ? scenario.report.success
                        ? '主体任务完成'
                        : '增强演示回放'
                      : scenario.report.success
                        ? '任务完成'
                        : '结果回放'}
                  </strong>
                </div>
              </>
            ) : judgeMode ? (
              <>
                <div className="map-panel__overlay map-panel__overlay--top-left map-panel__overlay--focus">
                  <span>当前目标</span>
                  <strong>{currentTask?.title ?? scenario.parsedMission.intent}</strong>
                </div>

                <div className="map-panel__overlay map-panel__overlay--top-right map-panel__overlay--compact">
                  <span>{formatPresentationPhase(scenario.runtime.executionPhase)}</span>
                  <strong>{formatStrategyLabel(scenario.id)}</strong>
                </div>

                <div className="map-panel__overlay map-panel__overlay--bottom-right map-panel__overlay--compact">
                  <span>任务进度</span>
                  <strong>{Math.round(scenario.runtime.progress * 100)}%</strong>
                </div>
              </>
            ) : null}
          </div>

          {presentation === 'live' ? (
            <div className="innovation-stage-dock">
              <RouteRoleLegend scenario={scenario} />
              <div className="innovation-stage-dock__cards">
                <article>
                  <span>任务对象</span>
                  <strong>{scenario.parsedMission.tasks.length} 个目标已对象化</strong>
                  <p>{currentTask?.title ?? scenario.parsedMission.intent}</p>
                </article>
                <article>
                  <span>分层协同</span>
                  <strong>A* 主路径 + 安全执行链</strong>
                  <p>{scenario.id === 'rl' || scenario.id === 'hybrid' ? '智能增强链参与局部修正' : '智能增强链保持监测窗口'}</p>
                </article>
                <article>
                  <span>闭环沉淀</span>
                  <strong>报告与任务记忆同步</strong>
                  <p>完成后写入详细复盘，用于相似任务推荐。</p>
                </article>
              </div>
            </div>
          ) : null}
        </>
      )}

      {shouldStreamCamera ? (
        <MissionCockpitOverlay
          currentTaskTitle={currentTask?.title ?? scenario.parsedMission.intent}
          executionLabel={formatPresentationPhase(scenario.runtime.executionPhase)}
          frame={
            cameraFrame ??
            storedKeyframe ?? {
              strategy: scenario.id,
              state: cameraState,
              cameraId: 'front_center',
              mimeType: 'image/png',
              imageBase64: null,
              width: null,
              height: null,
              timestamp: new Date().toISOString(),
              note: cameraNote,
            }
          }
          onClose={() => setCockpitOpen(false)}
          open={cockpitOpen}
          strategyLabel={formatStrategyLabel(scenario.id)}
        />
      ) : null}
    </section>
  )
}
