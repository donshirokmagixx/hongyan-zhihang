import type { PathCheck } from '@/types/runView'

const stateNames: Record<string, string> = { clear: '几何可覆盖', blocked: '路径被阻挡', unknown: '通行空间未核实' }
const reasons: Record<string, string> = {
  outside_region_envelope: '机体包络超出区域', obstacle_intersection: '穿过障碍物', no_entry_intersection: '穿过禁入区',
  explicit_unknown_intersection: '穿过标注未知区', unverified_free_space: '缺少已核查自由空间',
  read_only_path_diagnostic: '只读路径诊断', region_review_pending: '区域待审核', envelope_not_measured: '机体和定位裕量待测',
  hypothetical_start: '使用假设起点', historical_pose_not_execution_authority: '历史机体估计不授权动作',
  body_pose_not_current: '机体估计已过期或时钟不可比较', task_constraints_require_independent_geometry_review: '任务限制尚需独立几何核验',
}

export function PathCheckSummary({ check }: { check?: PathCheck }) {
  if (!check) return <p className="runtime-note">当前事件范围内尚无同次运行的路径核验。</p>
  return <div className="runtime-path-result" role="status">
    <p className="runtime-note">已保存的路径核验 · {check.runId === null ? '任务启动前' : '当前运行'} · {check.pathCheckId.slice(-8)}</p>
    <h3>{stateNames[check.geometryState]} · 未执行运动</h3>
    <dl className="runtime-facts runtime-facts--compact">
      <div><dt>起点来源</dt><dd>{check.startSource === 'recorded_body' ? '已记录机体估计' : '手工假设坐标'}</dd></div>
      <div><dt>机体与定位包络</dt><dd>XY ±{check.marginsMeters.x} m，Z ±{check.marginsMeters.z} m</dd></div>
      <div><dt>区域版本</dt><dd><code>{check.regionId}</code></dd></div>
    </dl>
    <ol>{check.segments.map(segment => <li key={segment.index}>第 {segment.index + 1} 段 · {segment.lengthMeters.toFixed(2)} m · {stateNames[segment.state] || segment.state}{segment.reasons.length ? `：${segment.reasons.map(r => reasons[r] || r).join('；')}` : ''}</li>)}</ol>
    <p className="runtime-note">{check.blockingReasons.map(r => reasons[r] || r).join('；')}。本结果不计入导航到达或取证完成。</p>
  </div>
}
