import { useEffect, useRef, useState } from 'react'

export function SearchBar({ query = '', spaceId }: { query?: string; spaceId?: string }) {
  const input = useRef<HTMLInputElement>(null)
  const [filled, setFilled] = useState(Boolean(query))

  useEffect(() => {
    function focusSearch(event: KeyboardEvent) {
      if (event.key !== '/' || event.altKey || event.ctrlKey || event.metaKey) return
      if (event.target instanceof HTMLElement &&
          (event.target.closest('input, textarea, select') || event.target.isContentEditable)) return
      event.preventDefault()
      input.current?.focus()
    }

    window.addEventListener('keydown', focusSearch)
    return () => window.removeEventListener('keydown', focusSearch)
  }, [])

  return (
    <form className="search" role="search" action="/search" method="get" onSubmit={(event) => {
      const field = input.current
      if (!field) return
      field.value = field.value.trim()
      if (!field.value) {
        event.preventDefault()
        field.focus()
      }
    }}>
      {spaceId && <input type="hidden" name="space" value={spaceId} />}
      <picture className="search__icon">
        <source media="(max-width: 600px)" srcSet="/assets/search-mobile.svg" />
        <img src="/assets/search-desktop.svg" alt="" />
      </picture>
      <input
        ref={input}
        type="search"
        name="q"
        aria-label="Поиск по роликам"
        defaultValue={query}
        placeholder="Опишите ролик: что сказали, написали или показали"
        maxLength={300}
        required
        onChange={(event) => setFilled(Boolean(event.target.value))}
      />
      {query ? (
        <a className="search__reset" href="/" aria-label="Сбросить поиск и вернуться на главную">×</a>
      ) : filled && (
        <button className="search__reset" type="button" aria-label="Очистить поле" onClick={() => {
          if (!input.current) return
          input.current.value = ''
          setFilled(false)
          input.current.focus()
        }}>×</button>
      )}
      <kbd aria-hidden="true">/</kbd>
      <button type="submit">Найти</button>
    </form>
  )
}
