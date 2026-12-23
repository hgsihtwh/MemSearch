export function Loading({ children = 'Загружаем…' }: { children?: string }) {
  return <p className="state" role="status">{children}</p>
}

export function LoadError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="state" role="alert">
      <p>{message}</p>
      <button type="button" className="button button--secondary" onClick={onRetry}>Попробовать ещё раз</button>
    </div>
  )
}

export function LoadMore({ list }: {
  list: { hasMore: boolean; pending: boolean; moreError: string; more: () => void }
}) {
  if (!list.hasMore) return null
  return (
    <div className="load-more">
      {list.moreError && <p className="form-error" role="alert">{list.moreError}</p>}
      <button type="button" className="button button--secondary" disabled={list.pending} onClick={list.more}>
        {list.pending ? 'Загружаем…' : 'Показать ещё'}
      </button>
    </div>
  )
}
