export const runtimeStateNames: Record<string, string> = {
  draft: '待启动', running: '只读采集中', paused: '已暂停', unconfirmed: '采集结束，巡检未确认',
  failed: '执行失败', aborted: '已中止', interrupted: '服务中断，未自动续接',
}

export const runtimeEventNames: Record<string, string> = {
  mission_created: '任务契约已保存', mission_started: '开始只读采集', observation_captured: '真实观测已保存',
  shadow_decision: '记录影子观察建议', evidence_unconfirmed: '证据仍未确认', foresight_unavailable: '预测模型尚未就绪',
  shadow_collection_complete: '达到观察预算', perception_diagnostic: '保存模型或几何诊断',
  task_paused: '暂停采集', task_resumed: '继续采集', task_aborted: '中止采集',
  runtime_error: '运行异常', runtime_shutdown: '运行服务关闭', runtime_recovered_without_replay: '恢复记录，未重放动作',
  time_budget_exhausted: '时间预算耗尽', observation_after_budget: '预算结束后的观测未采用',
  observation_ignored_after_state_change: '状态改变后的观测未采用',
  capture_requested: '已提交采集请求', capture_finished: '采集工件已返回', capture_failed: '采集请求失败',
  capture_budget_exhausted: '采集资源预算耗尽', capture_worker_stopped: '采集进程已退出',
  capture_worker_exit_unconfirmed: '采集进程退出尚未确认', perception_requested: '已提交感知请求',
  perception_request_failed: '感知请求失败，已保留请求成本',
  capture_worker_preparing: '准备采集进程', capture_worker_registered: '采集进程身份已登记',
  capture_worker_ready: '采集进程已就绪', resource_usage_reconciled: '采集占用与成本已核对',
  capture_recovery_blocked: '采集占用核对受阻',
  path_check_completed: '整段路径影子核验已保存',
  geometry_survey_requested: '开始整理已保存的低空几何证据',
  geometry_survey_ready: '低空几何证据包已保存，待复核',
  geometry_survey_failed: '低空几何证据整理失败',
  geometry_survey_interrupted: '证据整理中断，未自动重放',
  geometry_survey_reviewed: '复核补证或退回意见已保存',
  camera_reserved: '地面相机资源已预留',
  camera_collection_reserved: '地面相机采集任务已绑定',
  camera_job_queued: '相机操作已排队',
  camera_original_saved: '原始相机姿态已保存',
  camera_point_requested: '请求转到取证视角',
  camera_point_submitted: '取证视角动作已登记',
  camera_point_sent: '取证视角动作已发送',
  camera_point_verified: '真实回读已核实取证视角',
  camera_restore_requested: '请求恢复原始相机姿态',
  camera_restore_started: '开始恢复原始相机姿态',
  camera_restore_submitted: '相机恢复动作已登记',
  camera_restore_sent: '相机恢复动作已发送',
  camera_job_finished: '相机操作已结束',
  camera_state_changed: '相机回读状态已更新',
  camera_lease_expired: '相机心跳中断，进入恢复',
  camera_quarantined: '相机状态已隔离，等待核查',
  camera_recovery_requested: '已请求核查并恢复原始相机姿态',
  camera_mount_frame_recovered: '已核对相机父挂载坐标',
  camera_collection_start_failed: '相机采集启动未确认',
  camera_capture_rejected: '观测与取证视角不符，未采用',
  camera_restoration_unconfirmed: '相机恢复尚未确认，保留占用',
}

export const runtimeResultLabels: Record<string, string> = {
  navigation_success: '导航到达', visual_goal_verified: '视觉目标核验', inspection_complete: '巡检取证',
  landing_success: '降落结果', mission_success: '任务完成',
}

export function runtimeResultText(value?: string) {
  if (value === 'satisfied') return '已满足'
  if (value === 'violated' || value === 'failed') return '未满足'
  if (value === 'not_applicable') return '不适用'
  return value && value !== 'unknown' ? `原始状态：${value}` : '未确认'
}

export function runtimeTime(value?: string) {
  if (!value || Number.isNaN(Date.parse(value))) return '未记录'
  return new Date(value).toLocaleString('zh-CN', { hour12: false })
}
