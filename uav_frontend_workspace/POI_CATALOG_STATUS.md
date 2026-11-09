# CityEnviron POI Catalog Status

## Current Status

- Formal catalog file:
  - `city_environ_poi_catalog.v1.json`
- Source candidate file:
  - `city_environ_poi_candidates.json`

## Formal POIs

The following 8 points have been formally named and can be used by:

- frontend map rendering
- LLM target selection
- A* mission planning
- RL fixed-goal demo mode

Formal points:

1. `poi_central_fountain_lawn_01`
   - 中心喷泉草坪
2. `poi_international_tower_roof_01`
   - 国际大厦楼顶
3. `poi_financial_center_perimeter_01`
   - 金融中心外围
4. `poi_construction_intersection_01`
   - 施工路口
5. `poi_new_town_community_01`
   - 新城社区
6. `poi_rooftop_solar_array_01`
   - 楼顶太阳能板群
7. `poi_task_dispatch_center_tower_01`
   - 任务调度中心塔
8. `poi_west_city_intersection_01`
   - 西城十字路口

## Pending Review

The following point is still kept only as a raw candidate:

- `poi_candidate_02`

Reason:

- location saved successfully
- final semantic meaning has not been confirmed
- not yet promoted into the formal catalog

## Recommended Next Step

Before moving on to frontend implementation, do one small cleanup pass:

1. confirm whether `poi_candidate_02` should be kept or discarded
2. treat `city_environ_poi_catalog.v1.json` as the first frontend/LLM-facing POI source
3. keep `city_environ_poi_candidates.json` as the editable working file
