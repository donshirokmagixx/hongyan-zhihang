import type { MissionEvent } from '@/types/mission'

interface EventTimelineProps {
  events: MissionEvent[]
  title: string
  presentationMode?: boolean
}

export function EventTimeline({
  events,
  title,
  presentationMode = false,
}: EventTimelineProps) {
  const visibleEvents = presentationMode ? events.slice(0, 4) : events

  return (
    <section className={`surface-card ${presentationMode ? 'event-timeline--presentation' : ''}`}>
      <div className="panel-headline">
        <div>
          <p className="panel-eyebrow">{presentationMode ? '执行时间线' : '任务事件'}</p>
          <h2>{title}</h2>
        </div>
        <span className="panel-meta">{presentationMode ? '关键节点' : `${events.length} 条`}</span>
      </div>

      <div className="timeline-list">
        {visibleEvents.map((event) => (
          <article
            key={event.id}
            className={`timeline-item timeline-item--${event.severity}`}
          >
            <div className="timeline-item__dot" />
            <div className="timeline-item__content">
              <div className="timeline-item__topline">
                <strong>{event.title}</strong>
                <span>{event.timestamp}</span>
              </div>
              <p>{event.detail}</p>
            </div>
          </article>
        ))}
      </div>
    </section>
  )
}
