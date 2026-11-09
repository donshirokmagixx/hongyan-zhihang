import {
  findFormalPoiById,
  getFormalPoiCatalog,
  poiToPoint,
} from '@/services/poiCatalog'
import type {
  BridgeStatus,
  MissionReport,
  MissionTask,
  PoiCatalogEntry,
  TelemetryMetric,
} from '@/types/mission'

export function requirePoi(id: string) {
  const poi = findFormalPoiById(id)

  if (!poi) {
    throw new Error(`Formal POI not found: ${id}`)
  }

  return poi
}

export function toCoord(
  poi: PoiCatalogEntry,
  altitude: number,
): [number, number, number] {
  return [poi.coordXyM[0], poi.coordXyM[1], altitude]
}

export function taskFromPoi(
  poi: PoiCatalogEntry,
  title: string,
  priority: number,
  reason: string,
  status: MissionTask['status'],
) {
  return {
    id: `${poi.id}-task`,
    title,
    priority,
    poiId: poi.id,
    coord: toCoord(poi, poi.altitudeProfiles.astar),
    reason,
    status,
  }
}

export function metric(
  id: string,
  label: string,
  unit: string,
  value: number,
  change: string,
  trend: number[],
  accent: TelemetryMetric['accent'],
): TelemetryMetric {
  return { id, label, unit, value, change, trend, accent }
}

export function report(
  base: Omit<MissionReport, 'factSummary' | 'highlights' | 'nextStep' | 'llmSummary'> & {
    factSummary: MissionReport['factSummary']
    highlights: MissionReport['highlights']
    nextStep: string
    llmSummary: string
  },
) {
  return base
}

export const sharedBridgeStatus: BridgeStatus[] = [
  {
    deployTarget: 'Simulation',
    nodes: [
      {
        label: 'Mission Bridge 任务桥',
        value: 'Mock 在线',
        detail: '统一的第一阶段 adapter 同时驱动 Mission Control 与 Mission Report。',
        status: 'connected',
      },
      {
        label: 'UE4 窗口',
        value: '外部视图',
        detail: 'A* Live 与 RL Live 的主渲染面保持在浏览器之外。',
        status: 'mock',
      },
      {
        label: 'PyQt 遥测',
        value: '可选细节视图',
        detail: 'SimpleAvoid Showcase 继续兼容现有评估界面。',
        status: 'mock',
      },
    ],
  },
  {
    deployTarget: 'HITL',
    nodes: [
      {
        label: 'PX4',
        value: '预留',
        detail: '第一阶段仅保留接口卡片，不做真实接线。',
        status: 'reserved',
      },
      {
        label: 'QGC',
        value: '预留',
        detail: '地面站界面保留给后续硬件验证阶段。',
        status: 'reserved',
      },
    ],
  },
  {
    deployTarget: 'Real-Ready',
    nodes: [
      {
        label: 'MAVLink',
        value: '预留',
        detail: '协议 bridge 当前只保留类型边界。',
        status: 'reserved',
      },
      {
        label: 'RK3576',
        value: '预留',
        detail: '伴随计算机集成仍属于后续执行侧工作。',
        status: 'reserved',
      },
    ],
  },
]

export const catalog = getFormalPoiCatalog()

export const astarLaunch = requirePoi('poi_international_tower_roof_01')
export const astarSolar = requirePoi('poi_rooftop_solar_array_01')
export const astarDispatch = requirePoi('poi_task_dispatch_center_tower_01')
export const astarConstruction = requirePoi('poi_construction_intersection_01')
export const rlStart = requirePoi('poi_central_fountain_lawn_01')
export const rlGoal = requirePoi('poi_rooftop_solar_array_01')
export const hybridOrigin = requirePoi('poi_new_town_community_01')
export const hybridGoal = requirePoi('poi_west_city_intersection_01')
export const simpleAvoidRouteStart = { x: 18, y: 74, z: 0 }
export const simpleAvoidRouteGoal = { x: 84, y: 18, z: 0 }

export const sharedPoints = {
  astarLaunch: poiToPoint(astarLaunch, 80),
  astarSolar: poiToPoint(astarSolar, 80),
  astarDispatch: poiToPoint(astarDispatch, 80),
  astarConstruction: poiToPoint(astarConstruction, 80),
  rlStart: poiToPoint(rlStart, 90),
  rlGoal: poiToPoint(rlGoal, 90),
  hybridOrigin: poiToPoint(hybridOrigin, 85),
  hybridGoal: poiToPoint(hybridGoal, 85),
}
