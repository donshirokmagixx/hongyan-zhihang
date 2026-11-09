import { Outlet } from 'react-router-dom'
import { TopStatusBar } from '@/components/layout/TopStatusBar'
import { useRunSelection } from '@/hooks/useRunSelection'
import { RunSelectionProvider } from '@/hooks/RunSelectionProvider'
import type { MissionDeckSnapshot, MissionScenario } from '@/types/mission'
import './runSelection.css'
import '@/styles/researchTheme.css'

/** Kept for isolated legacy components; real-run routes never mount that store. */
export interface AppShellContext { snapshot: MissionDeckSnapshot; activeScenario: MissionScenario }

function SelectedRunShell() {
  const { connectionError, connected, selectedConfirmedAt, refresh } = useRunSelection()
  return <div className="app-shell app-shell--research">
    <a className="skip-link" href="#workspace-content">跳转到主要内容</a>
    <TopStatusBar />
    <main className="app-shell__content" id="workspace-content" tabIndex={-1}>
      {!connected && <div className="run-connection" role="status">
        <span>{connectionError || '正在连接独立任务运行时。'}{selectedConfirmedAt ? ` 保留最后确认记录：${new Date(selectedConfirmedAt).toLocaleString('zh-CN')}。` : ''}</span>
        <button type="button" onClick={refresh}>重新读取</button>
      </div>}
      <Outlet />
    </main>
  </div>
}

export function AppShell() {
  return <RunSelectionProvider><SelectedRunShell /></RunSelectionProvider>
}
