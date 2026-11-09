interface LoadingScreenProps {
  progress: number
  stages: string[]
  currentStage: string
}

export function LoadingScreen({
  progress,
  stages,
  currentStage,
}: LoadingScreenProps) {
  return (
    <div className="loading-screen">
      <div className="loading-screen__halo" />
      <div className="loading-screen__panel">
        <div className="loading-screen__eyebrow">AUTMS 系统初始化</div>
        <h1>任务控制台启动中</h1>
        <p>
          系统正在校准任务视图、任务输入与执行控制，准备进入 Mission Control 展示界面。
        </p>

        <div className="loading-screen__meter">
          <div className="loading-screen__meter-bar" style={{ width: `${progress}%` }} />
        </div>

        <div className="loading-screen__footer">
          <span>{currentStage}</span>
          <strong>{progress}%</strong>
        </div>

        <div className="loading-screen__stages">
          {stages.map((stage, index) => (
            <div
              key={stage}
              className={`loading-screen__stage ${
                progress / 100 > index / stages.length ? 'loading-screen__stage--done' : ''
              } ${stage === currentStage ? 'loading-screen__stage--active' : ''}`}
            >
              <span>{`0${index + 1}`}</span>
              <p>{stage}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
