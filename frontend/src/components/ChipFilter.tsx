import { useEffect, useRef } from 'react'
import { chipTone } from '../format'

export type ChipOption = { key: string; name: string }

/** Одна строка фильтра: первые варианты и выбранные видны сразу, остальные — в списке «Ещё». */
export function ChipFilter({ label, options, selected, limit, onToggle, onClear }: {
  label: string
  options: readonly ChipOption[]
  selected: readonly string[]
  limit: number
  onToggle: (key: string) => void
  onClear: () => void
}) {
  const more = useRef<HTMLDetailsElement>(null)
  useEffect(() => {
    function closeOutside(event: PointerEvent) {
      if (more.current && event.target instanceof Node && !more.current.contains(event.target)) more.current.open = false
    }
    document.addEventListener('pointerdown', closeOutside)
    return () => document.removeEventListener('pointerdown', closeOutside)
  }, [])

  if (!options.length) return null
  const visible = options.filter(({ key }, index) => index < limit || selected.includes(key))
  const hidden = options.filter((option) => !visible.includes(option))
  return (
    <div className="chip-filter" role="group" aria-label={label}>
      <div className="chip-filter__row">
        <button type="button" className="space-chip" aria-pressed={!selected.length} onClick={onClear}>Все</button>
        {visible.map(({ key, name }) => (
          <button
            type="button"
            key={key}
            className={`space-chip space-chip--${chipTone(name)}`}
            aria-pressed={selected.includes(key)}
            onClick={() => onToggle(key)}
          >
            {name}
          </button>
        ))}
      </div>
      {hidden.length > 0 && (
        <details ref={more} className="home-dropdown chip-filter__more">
          <summary>Ещё {hidden.length}</summary>
          <div className="home-dropdown__panel">
            {hidden.map(({ key, name }) => (
              <button type="button" key={key} onClick={() => {
                onToggle(key)
                if (more.current) more.current.open = false
              }}>{name}</button>
            ))}
          </div>
        </details>
      )}
    </div>
  )
}
