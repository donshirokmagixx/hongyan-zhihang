import type { ReactNode, RefObject } from 'react'
import { DialogSurface } from './DialogSurface'

interface DetailDrawerProps {
  open: boolean
  onClose: () => void
  title: string
  description?: string
  children: ReactNode
  returnFocusRef?: RefObject<HTMLElement | null>
}

export function DetailDrawer(props: DetailDrawerProps) {
  return <DialogSurface {...props} variant="drawer" />
}
