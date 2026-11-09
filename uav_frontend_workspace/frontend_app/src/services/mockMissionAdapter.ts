import { buildMissionDeck } from '@/mocks/missionDeck'

let snapshotCache = buildMissionDeck()

export async function getMissionDeckSnapshot() {
  await new Promise((resolve) => {
    window.setTimeout(resolve, 120)
  })

  return snapshotCache
}

export function resetMissionDeckSnapshot() {
  snapshotCache = buildMissionDeck()
}
