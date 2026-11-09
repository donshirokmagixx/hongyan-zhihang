import { forwardRef, type ButtonHTMLAttributes } from 'react'
import { LoaderCircle } from 'lucide-react'
import './componentFeedback.css'

interface FeedbackButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  pending?: boolean
  loadingLabel?: string
}

/** Loading only reflects the caller's request; it never predicts a backend result. */
export const FeedbackButton = forwardRef<HTMLButtonElement, FeedbackButtonProps>(function FeedbackButton(
  { children, pending = false, loadingLabel, disabled, className = '', type = 'button', onPointerDown, onKeyDown, ...props }, ref,
) {
  return <button {...props} ref={ref} type={type} className={`ui-feedback-button ${className}`}
    disabled={disabled || pending} aria-busy={pending || undefined} data-pending={pending || undefined}
    onPointerDown={event => { event.currentTarget.dataset.input = 'pointer'; onPointerDown?.(event) }}
    onKeyDown={event => { event.currentTarget.dataset.input = 'keyboard'; onKeyDown?.(event) }}>
    <span className="ui-feedback-button__label" aria-hidden={pending || undefined}>{children}</span>
    <span className="ui-feedback-button__pending" aria-hidden={!pending}>
      <LoaderCircle size={15} aria-hidden="true" />{loadingLabel && <span>{loadingLabel}</span>}
      {!loadingLabel && <span className="ui-visually-hidden">处理中</span>}
    </span>
  </button>
})
