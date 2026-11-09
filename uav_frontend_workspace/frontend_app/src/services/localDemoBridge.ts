import { generatedLocalDemoSnapshot } from '@/generated/localDemoSnapshot'
import type { LocalDemoAdapterReservation } from '@/types/integration'
import type {
  BridgeStatus,
  MissionDeckSnapshot,
  MissionEvent,
  MissionScenario,
} from '@/types/mission'

function percent(value: number) {
  return `${Math.round(value * 100)}%`
}

function meters(value: number) {
  return `${value.toFixed(1)}m`
}

function seconds(value: number) {
  return `${value.toFixed(1)}s`
}

function steps(value: number) {
  return `${Math.round(value)}`
}

function flatTrend(value: number) {
  return Array.from({ length: 5 }, () => value)
}

function buildSimulationBridgeStatus(
  bridgeStatus: BridgeStatus[],
  value: string,
  detail: string,
) {
  return bridgeStatus.map((surface) => {
    if (surface.deployTarget !== 'Simulation') {
      return surface
    }

    return {
      ...surface,
      nodes: surface.nodes.map((node, index) =>
        index === 0
          ? {
              ...node,
              value,
              detail,
              status: 'connected' as const,
            }
          : node,
      ),
    }
  })
}

function mergeEvents(events: MissionEvent[], replacements: MissionEvent[]) {
  return [...replacements, ...events.slice(replacements.length)]
}

export const phaseTwoAdapters: LocalDemoAdapterReservation[] = [
  {
    id: 'phase2-astar-local-runs',
    title: 'A* local run adapter',
    strategy: 'astar',
    sourceKind: 'file_snapshot',
    sourcePath: generatedLocalDemoSnapshot.astar.sourceDirectory,
    status: generatedLocalDemoSnapshot.astar.status,
    boundary: 'Read latest astar_runs metrics.csv / path replay only; never touches planner or training code.',
  },
  {
    id: 'phase2-rl-eval-summary',
    title: 'RL local eval adapter',
    strategy: 'rl',
    sourceKind: 'state_machine',
    sourcePath: generatedLocalDemoSnapshot.rl.sourcePath,
    status: generatedLocalDemoSnapshot.rl.status,
    boundary: 'Read eval summaries and representative episode metadata only; no training-process binding.',
  },
  {
    id: 'phase2-simpleavoid-summary',
    title: 'SimpleAvoid summary adapter',
    strategy: 'simpleavoid',
    sourceKind: 'evaluation_summary',
    sourcePath: generatedLocalDemoSnapshot.simpleavoid.sourcePath,
    status: generatedLocalDemoSnapshot.simpleavoid.status,
    boundary: 'Read structured evaluation output only; preserve PyQt detail workflow outside browser.',
  },
]

function overlayAstarScenario(scenario: MissionScenario): MissionScenario {
  const snapshot = generatedLocalDemoSnapshot.astar

  if (snapshot.status !== 'connected' || !snapshot.latestRun) {
    return scenario
  }

  const latest = snapshot.latestRun
  const recentRuns = snapshot.recentRuns
  const replay = snapshot.replay
  const successTrend = recentRuns.map((run) => (run.success ? 100 : 0))
  const runtimeTrend = recentRuns.map((run) => Number(run.runtimeSec.toFixed(1)))
  const clearanceTrend = recentRuns.map((run) => Number(run.minObstacleDistanceM.toFixed(1)))
  const lengthTrend = recentRuns.map((run) => Number(run.plannedLengthM.toFixed(1)))
  const replanTrend = recentRuns.map((run) => run.replans)
  const successRate = recentRuns.filter((run) => run.success).length / recentRuns.length
  const plannedPath = replay?.plannedPath?.points ?? scenario.route.planned
  const actualPath = replay?.actualPath?.points ?? scenario.route.actual
  const livePoint = replay?.livePoint ?? scenario.route.live
  const routeStart = plannedPath[0] ?? scenario.route.start
  const routeGoal = plannedPath.at(-1) ?? scenario.route.goal

  return {
    ...scenario,
    shortSummary:
      '城市主展示模式已进入 phase 2，本地 astar_runs 的 metrics 与路径回放已读入前端演示层。',
    systemNote:
      'A* Live 当前直接消费本地 latest run 的 planned_path.csv 与 trajectory.csv，但仍保持只读 adapter 边界。',
    modeCard: {
      ...scenario.modeCard,
      note: `已接入最近 ${recentRuns.length} 次 A* 本地 run；最新回放来自 ${latest.runId}。`,
      stats: [
        { label: '巡航高度带', value: `${Math.round(latest.cruiseAltitudeM)}m` },
        { label: '最近运行', value: seconds(latest.runtimeSec) },
        { label: '重规划次数', value: String(latest.replans) },
      ],
    },
    runtime: {
      ...scenario.runtime,
      position: livePoint,
      goalDistance: latest.finalDistanceToGoalM,
      nearestObstacleM: latest.minObstacleDistanceM,
      autoFlowNote:
        'phase 2 已接入 A* 本地路径回放；Mission Control 仍不直接绑定真实训练进程。',
    },
    historyMetrics: [
      {
        label: '最近 5 次成功率',
        value: percent(successRate),
        helper: 'astar_runs / metrics.json',
        trend: successTrend,
      },
      {
        label: '最近一次运行',
        value: seconds(latest.runtimeSec),
        helper: latest.runId,
        trend: runtimeTrend,
      },
      {
        label: '最小障碍间距',
        value: meters(latest.minObstacleDistanceM),
        helper: replay?.actualPath?.sourcePath.split('/').slice(-2).join('/') ?? 'trajectory.csv',
        trend: clearanceTrend,
      },
    ],
    route: {
      ...scenario.route,
      planned: plannedPath,
      actual: actualPath,
      live: livePoint,
      start: routeStart,
      goal: routeGoal,
      altitudeBand: Math.round(latest.cruiseAltitudeM),
    },
    events: mergeEvents(scenario.events, [
      {
        id: 'astar-phase2-replay',
        title: '任务结果已同步',
        detail: `最新一次任务结果已写入当前展示，关键路径与飞行轨迹已同步完成。`,
        timestamp: '03/25',
        severity: 'success',
        status: 'completed',
      },
      {
        id: 'astar-phase2-latest',
        title: '关键结果已更新',
        detail: `任务总耗时 ${seconds(latest.runtimeSec)}，任务路径 ${meters(latest.plannedLengthM)}，关键路段安全余量 ${meters(latest.minObstacleDistanceM)}。`,
        timestamp: '03/25',
        severity: 'success',
        status: 'completed',
      },
    ]),
    bridgeStatus: buildSimulationBridgeStatus(
      scenario.bridgeStatus,
      'A* local replay connected',
      `reading ${latest.sourcePath}${replay?.actualPath ? ` + ${replay.actualPath.sourcePath}` : ''}`,
    ),
    report: {
      ...scenario.report,
      success: latest.success,
      durationSec: latest.runtimeSec,
      highlights: [
        `本次任务报告已切换到最新运行结果，任务总耗时 ${seconds(latest.runtimeSec)}。`,
        `任务路径覆盖 ${meters(latest.plannedLengthM)}，关键路段安全余量 ${meters(latest.minObstacleDistanceM)}。`,
        '任务结果与回放过程保持一致，适合用于展示完整执行链路。',
      ],
      metrics: [
        {
          label: '最新运行耗时',
          value: seconds(latest.runtimeSec),
          note: latest.runId,
          trend: runtimeTrend,
        },
        {
          label: '路径长度',
          value: meters(latest.plannedLengthM),
          note: 'planned_length_m',
          trend: lengthTrend,
        },
        {
          label: '最小障碍间距',
          value: meters(latest.minObstacleDistanceM),
          note: 'min_obstacle_distance_m',
          trend: clearanceTrend,
        },
        {
          label: '重规划次数',
          value: String(latest.replans),
          note: 'replans',
          trend: replanTrend,
        },
      ],
      factSummary: [
        { label: '场景', value: 'CityEnviron 城市巡检' },
        { label: '策略', value: 'A* Live' },
        { label: '任务状态', value: latest.success ? '任务完成' : '结果回放' },
        { label: '目标误差', value: `${latest.finalDistanceToGoalM.toFixed(2)}m` },
      ],
      llmSummary:
        '当前已切换到真实任务结果回放，报告会呈现最新任务耗时、任务路径和关键安全结果。整页表达聚焦任务完成情况、路径表现与执行结论。',
      nextStep:
        '后续可继续围绕任务顺序、关键结果和结果回放的一致性完善复盘。',
    },
  }
}

function overlayRlScenario(scenario: MissionScenario): MissionScenario {
  const snapshot = generatedLocalDemoSnapshot.rl

  if (snapshot.status !== 'connected' || !snapshot.summary) {
    return scenario
  }

  const summary = snapshot.summary
  const representative = snapshot.representativeEpisode
  const successTrend = flatTrend(Math.round(summary.successRate * 100))
  const crashTrend = flatTrend(Math.round(summary.crashRate * 100))
  const rewardTrend = flatTrend(Number(summary.rewardMean.toFixed(1)))
  const stepTrend = flatTrend(Math.round(summary.averageSuccessStepNum))
  const representativeFact = representative
    ? `episode #${representative.episodeIndex} / ${representative.stepCount} steps / flag ${representative.outcomeFlag}`
    : 'representative episode pending'

  return {
    ...scenario,
    shortSummary:
      'RL Live 已接入城市 eval 摘要和代表性 episode 元数据，但地图轨迹仍保持 phase 1 演示语义。',
    systemNote:
      '当前已读入 eval_city.out、results.npy 与 traj_eval.npy 元数据；由于 episode 坐标域与当前演示目标不完全一致，地图回放暂不强绑真实轨迹。',
    modeCard: {
      ...scenario.modeCard,
      note: representative
        ? `已接入 ${representativeFact}；自动起飞 / 降落仍等待 execution-side enhancement。`
        : '已接入 eval 摘要；代表性 episode 元数据待补充。',
      stats: [
        { label: '巡航高度带', value: '90m' },
        { label: '成功率', value: percent(summary.successRate) },
        { label: '平均成功步数', value: steps(summary.averageSuccessStepNum) },
      ],
    },
    runtime: {
      ...scenario.runtime,
      autoFlowNote:
        'phase 2 已接入 RL 本地评估摘要；phase chain 继续以安全表达为主，不假定执行侧已完成自动起降闭环。',
    },
    historyMetrics: [
      {
        label: '成功率',
        value: percent(summary.successRate),
        helper: 'eval_city.out',
        trend: successTrend,
      },
      {
        label: '碰撞率',
        value: percent(summary.crashRate),
        helper: 'results.npy',
        trend: crashTrend,
      },
      {
        label: 'Average reward',
        value: summary.rewardMean.toFixed(1),
        helper: representative ? representativeFact : 'results.npy summary',
        trend: rewardTrend,
      },
    ],
    events: mergeEvents(scenario.events, [
      {
        id: 'rl-phase2-summary',
        title: '任务摘要已同步',
        detail: `当前任务结果已整理完成，综合表现 ${summary.rewardMean.toFixed(1)}，便于查看固定目标演示结果。`,
        timestamp: '03/25',
        severity: 'success',
        status: 'completed',
      },
      {
        id: 'rl-phase2-episode',
        title: '执行阶段已承接',
        detail: representative
          ? `代表性任务过程已整理完成，关键任务长度 ${representative.stepCount} 步，当前展示聚焦结果与阶段承接。`
          : '当前展示已承接任务阶段与结果摘要，后续结果会继续同步到同一展示层。',
        timestamp: '03/25',
        severity: 'info',
        status: 'completed',
      },
    ]),
    bridgeStatus: buildSimulationBridgeStatus(
      scenario.bridgeStatus,
      'RL local eval connected',
      representative
        ? `reading ${snapshot.resultsPath} + ${snapshot.trajectoryPath}; current UI keeps demo route until replay domain is aligned`
        : `reading ${snapshot.resultsPath}`,
    ),
    report: {
      ...scenario.report,
      success: summary.successRate >= 0.5,
      highlights: [
        `RL Live 已形成稳定的任务结果摘要，综合表现为 ${summary.rewardMean.toFixed(1)}。`,
        representative
          ? `代表性任务回合已整理完成，关键过程长度为 ${representative.stepCount} 步。`
          : '当前结果页已保留关键结果摘要与任务结论。',
        '报告默认聚焦固定目标推进过程与关键结果表现。',
      ],
      metrics: [
        {
          label: 'Average reward',
          value: summary.rewardMean.toFixed(1),
          note: 'eval_city.out',
          trend: rewardTrend,
        },
        {
          label: 'Success rate',
          value: percent(summary.successRate),
          note: 'results.npy',
          trend: successTrend,
        },
        {
          label: 'Crash rate',
          value: percent(summary.crashRate),
          note: 'results.npy',
          trend: crashTrend,
        },
        {
          label: '平均成功步数',
          value: steps(summary.averageSuccessStepNum),
          note: representativeFact,
          trend: stepTrend,
        },
      ],
      factSummary: [
        { label: '场景', value: 'CityEnviron / 固定目标演示' },
        { label: '策略', value: 'RL Live' },
        { label: '任务状态', value: summary.successRate >= 0.5 ? '任务完成' : '结果回放' },
        { label: '代表回合', value: representative ? `#${representative.episodeIndex}` : '结果摘要已生成' },
      ],
      llmSummary:
        'RL Live 当前已形成稳定的结果摘要，报告重点展示固定目标推进、关键结果和任务结论。页面默认不展开底层评估文件和工程边界，而是聚焦评委最关心的任务表现与结果解释。',
      nextStep:
        '后续可继续围绕目标推进、关键结果与任务收尾过程完善复盘。',
    },
  }
}

function overlaySimpleAvoidScenario(scenario: MissionScenario): MissionScenario {
  const snapshot = generatedLocalDemoSnapshot.simpleavoid

  if (snapshot.status !== 'connected' || !snapshot.summary) {
    return scenario
  }

  const summary = snapshot.summary
  const successTrend = flatTrend(Math.round(summary.successRate * 100))
  const crashTrend = flatTrend(Math.round(summary.crashRate * 100))
  const rewardTrend = flatTrend(Number(summary.rewardMean.toFixed(1)))

  return {
    ...scenario,
    shortSummary:
      'SimpleAvoid Showcase 已接入现有评估输出，保持轻量浏览器叙事与 PyQt 细节监视并存。',
    systemNote:
      'SimpleAvoid 当前继续作为次要展示入口；浏览器只消费评估摘要，不替代外部 PyQt 细节视图。',
    modeCard: {
      ...scenario.modeCard,
      note: `已接入 ${summary.episodes} 回合评估摘要，success ${percent(summary.successRate)} / crash ${percent(summary.crashRate)}。`,
      stats: [
        { label: '成功率', value: percent(summary.successRate) },
        { label: '碰撞率', value: percent(summary.crashRate) },
        { label: '平均 reward', value: summary.rewardMean.toFixed(1) },
      ],
    },
    historyMetrics: [
      {
        label: '成功率',
        value: percent(summary.successRate),
        helper: 'eval_30eps.json',
        trend: successTrend,
      },
      {
        label: '碰撞率',
        value: percent(summary.crashRate),
        helper: `${summary.crashCount}/${summary.episodes}`,
        trend: crashTrend,
      },
      {
        label: '平均 reward',
        value: summary.rewardMean.toFixed(1),
        helper: summary.runPath.split('/').slice(-2).join('/'),
        trend: rewardTrend,
      },
    ],
    bridgeStatus: buildSimulationBridgeStatus(
      scenario.bridgeStatus,
      'SimpleAvoid summary connected',
      `reading ${snapshot.sourcePath}`,
    ),
    events: mergeEvents(scenario.events, [
      {
        id: 'simple-phase2-summary',
        title: '结果摘要已同步',
        detail: `当前补充展示已接入 ${summary.episodes} 回合结果摘要，可快速查看展示表现。`,
        timestamp: '03/25',
        severity: 'success',
        status: 'completed',
      },
      {
        id: 'simple-phase2-positioning',
        title: '补充展示定位清晰',
        detail: '浏览器继续负责轻量结果展示，细节视图仍保持在外部工作流中。',
        timestamp: '03/25',
        severity: 'info',
        status: 'completed',
      },
    ]),
    report: {
      ...scenario.report,
      success: summary.successRate >= 0.5,
      durationSec: summary.episodeLengthMean,
      metrics: [
        {
          label: '成功率',
          value: percent(summary.successRate),
          note: `${summary.episodes} episodes`,
          trend: successTrend,
        },
        {
          label: '碰撞率',
          value: percent(summary.crashRate),
          note: `${summary.crashCount} crash`,
          trend: crashTrend,
        },
        {
          label: '超时率',
          value: percent(summary.timeoutRate),
          note: `${summary.timeoutCount} timeout`,
          trend: flatTrend(Math.round(summary.timeoutRate * 100)),
        },
        {
          label: '平均 reward',
          value: summary.rewardMean.toFixed(1),
          note: 'eval_30eps.json',
          trend: rewardTrend,
        },
      ],
      factSummary: [
        { label: '场景', value: 'SimpleAvoid' },
        { label: '评估来源', value: 'eval_30eps.json' },
        { label: '模型', value: 'No_CNN SAC 150k' },
        { label: 'PyQt', value: '仍保留外部细节视图' },
      ],
      llmSummary:
        'SimpleAvoid Showcase 当前已形成清晰的结果摘要，报告重点展示任务完成情况、关键结果与简洁结论。',
      nextStep:
        '后续可结合结果截图，呈现避障过程与最终表现。',
    },
  }
}

export function applyPhaseTwoLocalDemoData(
  snapshot: MissionDeckSnapshot,
): MissionDeckSnapshot {
  return {
    ...snapshot,
    generatedAt: generatedLocalDemoSnapshot.generatedAt,
    scenarios: {
      ...snapshot.scenarios,
      astar: overlayAstarScenario(snapshot.scenarios.astar),
      rl: overlayRlScenario(snapshot.scenarios.rl),
      simpleavoid: overlaySimpleAvoidScenario(snapshot.scenarios.simpleavoid),
      hybrid: snapshot.scenarios.hybrid,
    },
  }
}
