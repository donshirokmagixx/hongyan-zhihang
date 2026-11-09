import { useEffect, useMemo, useState } from 'react'
import { RouterProvider } from 'react-router-dom'
import { LoadingScreen } from '@/components/common/LoadingScreen'
import { router } from '@/routes/router'

const bootStages = [
  '任务内核已启动',
  '城市任务图层已就绪',
  '任务规划已完成',
  '任务视图已联通',
  '控制台准备完成',
]

function App() {
  const [progress, setProgress] = useState(0)
  const [ready, setReady] = useState(false)
  const stageIndex = useMemo(
    () =>
      Math.min(
        bootStages.length - 1,
        Math.floor((progress / 100) * bootStages.length),
      ),
    [progress],
  )

  useEffect(() => {
    const totalDuration = 2800
    const startedAt = Date.now()
    const timer = window.setInterval(() => {
      const elapsedMs = Date.now() - startedAt
      const nextProgress = Math.min(
        100,
        Math.round((elapsedMs / totalDuration) * 100),
      )

      setProgress(nextProgress)

      if (elapsedMs >= totalDuration) {
        setReady(true)
      }
    }, 90)

    return () => {
      window.clearInterval(timer)
    }
  }, [])

  if (!ready && window.location.pathname !== '/fpv') {
    return (
      <LoadingScreen
        progress={progress}
        stages={bootStages}
        currentStage={bootStages[stageIndex]}
      />
    )
  }

  return <RouterProvider router={router} />
}

export default App
