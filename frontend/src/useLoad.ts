import { useCallback, useEffect, useState } from 'react'
import { errorText } from './api'

/** Загрузка данных: `load` нужно обернуть в useCallback. При перезагрузке старые данные остаются на экране. */
export function useLoad<T>(load: (signal: AbortSignal) => Promise<T>) {
  const [state, setState] = useState<{ data?: T; error?: string; source?: unknown }>({})
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    load(controller.signal).then(
      (data) => { if (!controller.signal.aborted) setState({ data, source: load }) },
      (failure) => {
        if (!controller.signal.aborted) setState((old) => ({
          data: old.source === load ? old.data : undefined,
          error: errorText(failure),
          source: load,
        }))
      },
    )
    return () => controller.abort()
  }, [load, attempt])

  const reload = useCallback(() => setAttempt((value) => value + 1), [])
  const current = state.source === load
  return {
    data: current ? state.data : undefined,
    error: current ? state.error : undefined,
    loading: !current,
    reload,
  }
}
