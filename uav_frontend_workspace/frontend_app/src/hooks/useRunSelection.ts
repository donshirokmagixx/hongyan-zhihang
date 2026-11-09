import { useContext } from 'react'
import { RunSelectionContext } from './runSelectionContext'

export function useRunSelection() {
  const value = useContext(RunSelectionContext)
  if (!value) throw new Error('RunSelectionProvider is required')
  return value
}
