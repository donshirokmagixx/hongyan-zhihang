interface SparklineProps {
  values: number[]
}

export function Sparkline({ values }: SparklineProps) {
  if (values.length === 0) {
    return null
  }

  const min = Math.min(...values)
  const max = Math.max(...values)
  const range = max - min || 1
  const points = values
    .map((value, index) => {
      const x = (index / Math.max(values.length - 1, 1)) * 100
      const y = 100 - ((value - min) / range) * 100

      return `${x},${y}`
    })
    .join(' ')

  return (
    <svg className="sparkline" preserveAspectRatio="none" viewBox="0 0 100 100">
      <polyline points={points} />
    </svg>
  )
}
