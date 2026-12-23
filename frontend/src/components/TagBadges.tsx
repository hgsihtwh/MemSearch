import type { Tag } from '../api'
import { toneOf } from '../format'

export function TagBadges({ tags, className = '', limit = tags.length }: {
  tags: readonly Tag[]
  className?: string
  limit?: number
}) {
  if (!tags.length) return null

  return (
    <ul className={`tag-badges ${className}`} aria-label="Теги">
      {tags.slice(0, limit).map(({ id, name }) => (
        <li key={id} className={`tag tag--${toneOf(name)}`}>{name}</li>
      ))}
    </ul>
  )
}
