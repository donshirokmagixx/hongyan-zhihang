import rawPoiCatalog from '../../../city_environ_poi_catalog.v1.json'
import type { GeoPoint, PoiCatalog, PoiCatalogEntry } from '@/types/mission'

interface RawPoiCatalog {
  schema_name: string
  schema_version: string
  scene_id: string
  source_annotation_file: string
  catalog_status: string
  default_altitude_profiles: {
    astar: number
    rl: number
  }
  formal_pois: Array<{
    id: string
    display_name: string
    scenario_name: string
    aliases: string[]
    feature_type: string
    coord_xy_m: [number, number]
    preferred_strategy: string
    supported_strategies: string[]
    altitude_profiles: {
      astar: number
      rl: number
    }
    surface_role: string
    allowed_mission_types: string[]
    capabilities: {
      can_launch_astar: boolean
      can_land_astar: boolean
      can_launch_rl: boolean
      can_land_rl: boolean
    }
    status: string
  }>
  pending_review: Array<{
    id: string
    feature_type: string
    coord_xy_m: [number, number]
    status: string
    notes: string
  }>
}

const typedRawPoiCatalog = rawPoiCatalog as RawPoiCatalog

const formalPoiCatalog: PoiCatalog = {
  schemaName: typedRawPoiCatalog.schema_name,
  schemaVersion: typedRawPoiCatalog.schema_version,
  sceneId: typedRawPoiCatalog.scene_id,
  sourceAnnotationFile: typedRawPoiCatalog.source_annotation_file,
  catalogStatus: typedRawPoiCatalog.catalog_status,
  defaultAltitudeProfiles: typedRawPoiCatalog.default_altitude_profiles,
  formalPois: typedRawPoiCatalog.formal_pois.map((poi) => ({
    id: poi.id,
    displayName: poi.display_name,
    scenarioName: poi.scenario_name,
    aliases: poi.aliases,
    featureType: poi.feature_type,
    coordXyM: poi.coord_xy_m,
    preferredStrategy: poi.preferred_strategy,
    supportedStrategies: poi.supported_strategies,
    altitudeProfiles: poi.altitude_profiles,
    surfaceRole: poi.surface_role,
    allowedMissionTypes: poi.allowed_mission_types,
    capabilities: {
      canLaunchAstar: poi.capabilities.can_launch_astar,
      canLandAstar: poi.capabilities.can_land_astar,
      canLaunchRl: poi.capabilities.can_launch_rl,
      canLandRl: poi.capabilities.can_land_rl,
    },
    status: poi.status,
  })),
  pendingReview: typedRawPoiCatalog.pending_review.map((poi) => ({
    id: poi.id,
    featureType: poi.feature_type,
    coordXyM: poi.coord_xy_m,
    status: poi.status,
    notes: poi.notes,
  })),
}

export function getFormalPoiCatalog() {
  return formalPoiCatalog
}

export function findFormalPoiById(id: string) {
  return formalPoiCatalog.formalPois.find((poi) => poi.id === id)
}

export function poiToPoint(poi: PoiCatalogEntry, altitude: number): GeoPoint {
  return {
    x: poi.coordXyM[0],
    y: poi.coordXyM[1],
    z: altitude,
  }
}
