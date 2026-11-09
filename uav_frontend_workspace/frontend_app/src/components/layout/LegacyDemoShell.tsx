import { useEffect, useState } from 'react'
import { Link, NavLink, Outlet } from 'react-router-dom'
import { useMissionDeck } from '@/hooks/useMissionDeck'
import { useMissionStore } from '@/stores/missionStore'
import { runtimeRequest } from '@/services/runtimeClient'
import type { AppShellContext } from './AppShell'

/** Mounted only after the BFF explicitly permits the isolated legacy configuration. */
function LegacyLoadedShell() {
  const { data: snapshot, isPending, error } = useMissionDeck()
  const selectedScenarioId = useMissionStore(state => state.selectedScenarioId)
  const selectedScenario = useMissionStore(state => state.scenarios[selectedScenarioId])
  const primeScenario = useMissionStore(state => state.primeScenario)

  useEffect(() => {
    if (snapshot) Object.values(snapshot.scenarios).forEach(primeScenario)
  }, [snapshot, primeScenario])

  if (isPending) return <div className="app-shell__state-card" role="status">正在读取旧演示配置……</div>
  if (error || !snapshot) return <div className="app-shell__state-card" role="alert">旧演示配置不可用。<Link to="/mission-control">返回研究总控</Link></div>
  const activeScenario = selectedScenario || snapshot.scenarios[selectedScenarioId]
  if (!activeScenario) return <div className="app-shell__state-card" role="alert">旧演示场景不存在。</div>
  const context: AppShellContext = { snapshot, activeScenario }
  return <Outlet context={context} />
}

export function LegacyDemoShell() {
  const [gate, setGate] = useState({ allowed: false, checked: false, reason: '' })

  useEffect(() => {
    const abort = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function checkMode() {
      try {
        const result = await runtimeRequest<{ researchMode: boolean }>('/api/runtime/bridge', undefined, abort.signal)
        if (abort.signal.aborted) return
        setGate({ allowed: result.researchMode === false, checked: true, reason: result.researchMode === false ? '' : '当前 BFF 已启用研究运行模式。' })
      } catch {
        if (abort.signal.aborted) return
        setGate({ allowed: false, checked: true, reason: '无法核对 BFF 运行配置，旧演示暂时锁定。' })
      }
      if (!abort.signal.aborted) timer = setTimeout(() => void checkMode(), 3000)
    }
    void checkMode()
    return () => { abort.abort(); clearTimeout(timer) }
  }, [])

  return <div className="app-shell">
    <header className="top-status-bar">
      <div className="top-status-bar__brand"><div className="top-status-bar__logo">AU</div><div><div className="top-status-bar__eyebrow">独立旧演示配置</div><strong>AUTMS 旧版演示</strong></div></div>
      <nav className="top-status-bar__nav" aria-label="旧演示页面">
        {[['/legacy-demo/control', '旧版总控'], ['/legacy-demo/report', '旧版报告'], ['/mission-control', '返回研究总控']].map(([path, label]) => <NavLink key={path} to={path} className={({ isActive }) => `top-status-bar__link ${isActive ? 'top-status-bar__link--active' : ''}`}>{label}</NavLink>)}
      </nav>
    </header>
    <main className="app-shell__content">
      <section className="surface-card" style={{ padding: 18, borderRadius: 12, marginBottom: 20 }}>
        <strong>旧版混合来源／静态示例 · 不计入研究验收</strong>
        <p>此入口保留旧演示的原有人工操作。快照、展示文案及模拟时间线与真实研究任务分开；AI 总结仅在点击按钮后请求。</p>
      </section>
      {!gate.allowed ? <section className="app-shell__state-card" role="status"><h1>{gate.checked ? '旧演示已锁定' : '正在核对旧演示配置'}</h1><p>{gate.reason || '仅在 BFF 明确处于旧演示模式时开放。'}</p><Link to="/mission-control">返回研究总控</Link></section> : <LegacyLoadedShell />}
    </main>
  </div>
}
