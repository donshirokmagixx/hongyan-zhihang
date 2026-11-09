import { useQuery } from '@tanstack/react-query'
import { getMissionDeckSnapshot } from '@/services/mockMissionAdapter'

export function useMissionDeck() {
  return useQuery({
    queryKey: ['mission-deck'],
    queryFn: getMissionDeckSnapshot,
  })
}
