import { useSyncExternalStore } from 'react'

function subscribe(callback: () => void) {
  window.addEventListener('resize', callback)
  return () => window.removeEventListener('resize', callback)
}

function getColumnCount() {
  if (window.innerWidth <= 600) return 2
  if (window.innerWidth <= 900) return 3
  if (window.innerWidth <= 1150) return 4
  return 5
}

export function useVideoColumns() {
  return useSyncExternalStore(subscribe, getColumnCount)
}
