import { useEffect, useId, useRef, type ReactNode, type RefObject } from 'react'
import { createPortal } from 'react-dom'
import { X } from 'lucide-react'
import './componentFeedback.css'

interface DialogSurfaceProps {
  open: boolean
  onClose: () => void
  title: string
  description?: string
  children: ReactNode
  variant: 'drawer' | 'lightbox'
  returnFocusRef?: RefObject<HTMLElement | null>
}

let scrollLocks = 0
let initialBodyOverflow = ''

function lockPageScroll() {
  if (scrollLocks++ === 0) {
    initialBodyOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
  }
  let released = false
  return () => {
    if (released) return
    released = true
    if (--scrollLocks === 0) document.body.style.overflow = initialBodyOverflow
  }
}

/** Native modal semantics provide the focus boundary and make the background inert. */
export function DialogSurface({ open, onClose, title, description, children, variant, returnFocusRef }: DialogSurfaceProps) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const returnTargetRef = useRef<HTMLElement | null>(null)
  const releaseScrollRef = useRef<(() => void) | null>(null)
  const animationRef = useRef<Animation | null>(null)
  const inputRef = useRef<'keyboard' | 'pointer'>('keyboard')
  const titleId = useId()
  const descriptionId = useId()

  useEffect(() => {
    const dialog = dialogRef.current
    const markPointer = () => { inputRef.current = 'pointer' }
    const markKeyboard = () => { inputRef.current = 'keyboard' }
    document.addEventListener('pointerdown', markPointer, true)
    document.addEventListener('keydown', markKeyboard, true)
    return () => {
      document.removeEventListener('pointerdown', markPointer, true)
      document.removeEventListener('keydown', markKeyboard, true)
      animationRef.current?.cancel()
      dialog?.close()
      releaseScrollRef.current?.()
      releaseScrollRef.current = null
    }
  }, [])

  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return
    animationRef.current?.cancel()
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const animate = inputRef.current === 'pointer' && !reducedMotion && typeof dialog.animate === 'function'
    const offset = variant === 'drawer' ? 'translateX(16px)' : 'translateY(6px)'
    if (open) {
      if (!dialog.open) {
        returnTargetRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
        dialog.showModal()
        releaseScrollRef.current = lockPageScroll()
        if (animate) animationRef.current = dialog.animate([
          { opacity: 0, transform: offset },
          { opacity: 1, transform: 'none' },
        ], { duration: 180, easing: 'cubic-bezier(0.23, 1, 0.32, 1)' })
      }
      return
    }
    if (!dialog.open) return
    const close = () => {
      dialog.close()
      releaseScrollRef.current?.()
      releaseScrollRef.current = null
      const target = returnFocusRef?.current ?? returnTargetRef.current
      if (target?.isConnected) target.focus({ preventScroll: true })
    }
    if (!animate) {
      close()
      return
    }
    const exit = dialog.animate([
      { opacity: 1, transform: 'none' },
      { opacity: 0, transform: offset },
    ], { duration: 120, easing: 'cubic-bezier(0.23, 1, 0.32, 1)' })
    animationRef.current = exit
    exit.finished.then(close).catch(() => { /* A rapid re-open cancels this close. */ })
  }, [open, returnFocusRef, variant])

  return createPortal(<dialog ref={dialogRef} className={`ui-dialog ui-dialog--${variant}`}
    aria-labelledby={titleId} aria-describedby={description ? descriptionId : undefined}
    onCancel={event => { event.preventDefault(); onClose() }}
    onClick={event => {
      if (event.target !== event.currentTarget) return
      const bounds = event.currentTarget.getBoundingClientRect()
      if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) onClose()
    }}>
    <header className="ui-dialog__header">
      <div><h2 id={titleId}>{title}</h2>{description && <p id={descriptionId}>{description}</p>}</div>
      <button type="button" className="ui-dialog__close" aria-label={`关闭${title}`} onClick={onClose} autoFocus
        onPointerDown={event => { event.currentTarget.dataset.input = 'pointer' }}
        onKeyDown={event => { event.currentTarget.dataset.input = 'keyboard' }}>
        <X size={18} aria-hidden="true" />
      </button>
    </header>
    <div className="ui-dialog__body">{children}</div>
  </dialog>, document.body)
}
