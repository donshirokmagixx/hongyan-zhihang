import { createBrowserRouter, Navigate } from 'react-router-dom'
import { IndexRedirect } from './IndexRedirect'
import { AppShell } from '@/components/layout/AppShell'
import { SelectedRunControlPage, SelectedRunReportPage } from '@/pages/SelectedRunPage'

export const router = createBrowserRouter([
  {
    path: '/fpv',
    hydrateFallbackElement: <p role="status" style={{ padding: 32 }}>正在加载 FPV 实验工作台…</p>,
    lazy: async () => ({ Component: (await import('@/pages/FpvLabPage')).FpvLabPage }),
  },
  {
    path: '/legacy-demo',
    lazy: async () => ({ Component: (await import('@/components/layout/LegacyDemoShell')).LegacyDemoShell }),
    children: [
      { index: true, element: <Navigate replace to="/legacy-demo/control" /> },
      { path: 'control', lazy: async () => ({ Component: (await import('@/pages/MissionControlPage')).MissionControlPage }) },
      { path: 'report', lazy: async () => ({ Component: (await import('@/pages/MissionReportPage')).MissionReportPage }) },
    ],
  },
  {
    path: '/',
    element: <AppShell />,
    children: [
      {
        index: true,
        element: <IndexRedirect />,
      },
      {
        path: 'mission-control',
        element: <SelectedRunControlPage />,
      },
      {
        path: 'mission-report',
        element: <SelectedRunReportPage />,
      },
      {
        path: 'research',
        lazy: async () => ({ Component: (await import('@/pages/ResearchRuntimePage')).ResearchRuntimePage }),
      },
    ],
  },
])
