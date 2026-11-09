import { useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { RunSelectionContext as Context } from './runSelectionContext'
import type { RunSelection } from './runSelectionContext'
import { mergeEvents, parseRunRef, projectMission, runKey, runRefSearch, validateRuntimeRef } from '@/services/runProjection'
import { runtimeRequest, RuntimeRequestError } from '@/services/runtimeClient'
import type { LegacyRecord } from '@/types/legacyRecord'
import type { DiagnosticReport, ExecutionStatus, MissionRunViewModel, PerceptionHealth, ResearchMission, RunRef, RuntimeEvent, RuntimeHealth } from '@/types/runView'
import type { ObservationTask, ObservationTaskReport } from '@/types/observationTask'
import { validateObservationTaskReport } from '@/services/observationTasks'

const STORAGE_KEY = 'autms.run-selection.v1'
interface SelectionSnapshot {
  key: string
  model: MissionRunViewModel | null
  diagnostic: DiagnosticReport | null
  observationTaskReport: ObservationTaskReport | null
  confirmedAt: string | null
  error: string
}
const emptySnapshot = (key: string): SelectionSnapshot => ({ key, model: null, diagnostic: null, observationTaskReport: null, confirmedAt: null, error: '' })
const message = (error: unknown) => error instanceof Error ? error.message : String(error)
class IdentityError extends Error {}

export function RunSelectionProvider({ children }: { children: ReactNode }) {
  const location = useLocation()
  const navigate = useNavigate()
  const pathname = useRef(location.pathname)
  useEffect(() => { pathname.current = location.pathname }, [location.pathname])
  const parsed = useMemo(() => parseRunRef(location.search), [location.search])
  const ref = parsed.ref
  const key = ref ? runKey(ref) : ''
  const [revision, setRevision] = useState(0)
  const [missions, setMissions] = useState<ResearchMission[]>([])
  const [observationTasks, setObservationTasks] = useState<ObservationTask[]>([])
  const [legacyRecords, setLegacyRecords] = useState<LegacyRecord[]>([])
  const [health, setHealth] = useState<RuntimeHealth | null>(null)
  const [perception, setPerception] = useState<PerceptionHealth | null>(null)
  const [execution, setExecution] = useState<ExecutionStatus | null>(null)
  const [connected, setConnected] = useState(false)
  const [connectionError, setConnectionError] = useState('')
  const [lastConfirmedAt, setLastConfirmedAt] = useState<string | null>(null)
  const [snapshot, setSnapshot] = useState<SelectionSnapshot>(() => emptySnapshot(''))

  function select(next: RunRef | null) {
    navigate({ pathname: pathname.current, search: next ? runRefSearch(next) : '' })
  }

  useEffect(() => {
    const abort = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function poll() {
      const [h, list, vision, executor, legacy] = await Promise.allSettled([
        runtimeRequest<RuntimeHealth>('/api/runtime/health', undefined, abort.signal),
        runtimeRequest<{ missions: ResearchMission[] }>('/api/runtime/missions', undefined, abort.signal),
        runtimeRequest<PerceptionHealth>('/api/runtime/perception', undefined, abort.signal),
        runtimeRequest<ExecutionStatus>('/api/runtime/executor', undefined, abort.signal),
        runtimeRequest<{ records: LegacyRecord[] }>('/api/runtime/legacy-records', undefined, abort.signal),
      ])
      if (abort.signal.aborted) return
      if (legacy.status === 'fulfilled') setLegacyRecords(legacy.value.records)
      if (h.status === 'fulfilled' && h.value.service === 'autms-research-runtime') {
        setHealth(h.value)
        setConnected(true)
        setConnectionError('')
        setLastConfirmedAt(new Date().toISOString())
        if (list.status === 'fulfilled') setMissions(list.value.missions)
        if (vision.status === 'fulfilled') setPerception(vision.value)
        if (executor.status === 'fulfilled') setExecution(executor.value)
        if (h.value.capabilities.boundedObservationTasks) {
          try {
            const tasks = await runtimeRequest<{ tasks: ObservationTask[] }>('/api/runtime/observation-tasks', undefined, abort.signal)
            if (!abort.signal.aborted) setObservationTasks(tasks.tasks)
          } catch { /* This optional feature must not disconnect older task views. */ }
        } else setObservationTasks([])
      } else {
        setConnected(false)
        setConnectionError(h.status === 'rejected' ? message(h.reason) : '运行服务身份不符。')
      }
      timer = setTimeout(() => void poll(), 3000)
    }
    void poll()
    return () => { abort.abort(); clearTimeout(timer) }
  }, [revision])

  // A URL always wins. Stored choices are re-read and validated against current records.
  useEffect(() => {
    if (ref || parsed.error || !connected) return
    let saved: RunRef | null = null
    try {
      saved = parseRunRef(localStorage.getItem(STORAGE_KEY) || '').ref
      if (!saved) {
        const oldId = localStorage.getItem('autms.research.selected.v1')
        const old = missions.find(m => m.id === oldId)
        if (old) saved = { source: 'runtime', missionId: old.id, runId: old.runId, view: 'replay' }
      }
    } catch { /* Storage is only a convenience. */ }
    const exists = saved?.source === 'runtime' ? missions.some(m => m.id === saved.missionId && m.runId === saved.runId)
      : saved?.source === 'observation_task' ? Boolean(health?.capabilities.boundedObservationTasks)
      : saved?.source === 'diagnostic' ? execution?.diagnostics.some(d => d.id === saved.diagnosticId)
        : saved?.source === 'legacy_verified' ? legacyRecords.some(r => r.id === saved.legacyId) : false
    const first = missions[0]
    const next: RunRef | null = exists && saved ? saved : first
      ? { source: 'runtime', missionId: first.id, runId: first.runId, view: ['draft', 'running', 'paused'].includes(first.state) ? 'live' : 'replay' } : null
    if (next) navigate({ pathname: location.pathname, search: runRefSearch(next) }, { replace: true })
  }, [ref, parsed.error, connected, missions, observationTasks, health, execution, legacyRecords, navigate, location.pathname])

  useEffect(() => {
    if (ref?.source === 'legacy_verified' && legacyRecords.some(record => record.id === ref.legacyId)) {
      try { localStorage.setItem(STORAGE_KEY, runRefSearch(ref)) } catch { /* Optional persistence. */ }
    }
  }, [ref, legacyRecords])

  useEffect(() => {
    if (!ref || !['runtime', 'diagnostic', 'observation_task'].includes(ref.source)) return
    const current = ref
    const abort = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    let events: RuntimeEvent[] = []
    let cursor = 0
    async function poll() {
      let retryRead = false
      try {
        const checkedHealth = await runtimeRequest<RuntimeHealth>('/api/runtime/health', undefined, abort.signal)
        if (checkedHealth.service !== 'autms-research-runtime') throw new IdentityError('运行服务身份不符。')
        let model: MissionRunViewModel | null = null
        let diagnostic: DiagnosticReport | null = null
        let observationTaskReport: ObservationTaskReport | null = null
        if (current.source === 'runtime') {
          const base = `/api/runtime/missions/${encodeURIComponent(current.missionId)}`
          const [mission, batch] = await Promise.all([
            runtimeRequest<ResearchMission>(base, undefined, abort.signal),
            runtimeRequest<{ events: RuntimeEvent[] }>(`${base}/events?after=${cursor}`, undefined, abort.signal),
          ])
          try {
            validateRuntimeRef(current, mission)
            const merged = mergeEvents(events, batch.events, current.missionId)
            model = projectMission(mission, merged)
            events = merged
          } catch (error) { throw new IdentityError(message(error)) }
          cursor = model.eventCursor
        } else if (current.source === 'diagnostic') {
          diagnostic = await runtimeRequest<DiagnosticReport>(`/api/runtime/executor/diagnostics/${encodeURIComponent(current.diagnosticId)}/report`, undefined, abort.signal)
          if (diagnostic.diagnostic.id !== current.diagnosticId || diagnostic.events.some(e => e.diagnosticId && e.diagnosticId !== current.diagnosticId)) throw new IdentityError('诊断记录归属不符。')
        } else if (current.source === 'observation_task') {
          if (!checkedHealth.capabilities.boundedObservationTasks) throw new IdentityError('当前运行时未提供有限观察任务接口，请完成服务升级后重新读取。')
          observationTaskReport = await runtimeRequest<ObservationTaskReport>(`/api/runtime/observation-tasks/${encodeURIComponent(current.taskId)}/report`, undefined, abort.signal)
          try { validateObservationTaskReport(current, observationTaskReport) } catch (error) { throw new IdentityError(message(error)) }
        }
        if (abort.signal.aborted) return
        setSnapshot({ key, model, diagnostic, observationTaskReport, confirmedAt: new Date().toISOString(), error: '' })
        try { localStorage.setItem(STORAGE_KEY, runRefSearch(current)) } catch { /* Optional persistence. */ }
        // 0.4 binds one run to a mission; fill the canonical URL only after a real read.
        if (current.source === 'runtime' && !current.runId && model?.mission.runId) {
          navigate({ pathname: pathname.current, search: runRefSearch({ ...current, runId: model.mission.runId }) }, { replace: true })
        }
        if (current.source === 'observation_task' && !current.runId && observationTaskReport?.task.runId) {
          navigate({ pathname: pathname.current, search: runRefSearch({ ...current, runId: observationTaskReport.task.runId }) }, { replace: true })
        }
      } catch (error) {
        if (abort.signal.aborted) return
        const identityFailure = error instanceof IdentityError || (error instanceof RuntimeRequestError && [400, 404, 409].includes(error.status))
        retryRead = !identityFailure
        setSnapshot(previous => ({ ...(previous.key === key && !identityFailure ? previous : emptySnapshot(key)), error: message(error) }))
      }
      // Replay is a saved prefix; retry missing data and refresh on explicit request.
      if (!abort.signal.aborted && (current.view === 'live' || retryRead)) timer = setTimeout(() => void poll(), 2000)
    }
    void poll()
    return () => { abort.abort(); clearTimeout(timer) }
    // Identity includes the source, IDs and view. Page navigation keeps the same subscription.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, revision])

  const visible = snapshot.key === key ? snapshot : emptySnapshot(key)
  const value: RunSelection = {
    ref, search: ref ? runRefSearch(ref) : location.search, missions, observationTasks, observationTaskReport: visible.observationTaskReport, legacyRecords, health, perception, execution,
    connected, connectionError, selectionError: parsed.error || visible.error,
    model: visible.model, diagnostic: visible.diagnostic, lastConfirmedAt, selectedConfirmedAt: visible.confirmedAt,
    select, refresh: () => setRevision(value => value + 1),
  }
  return <Context.Provider value={value}>{children}</Context.Provider>
}
