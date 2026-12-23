import type { Group, Tag } from '../api'
import { videosCount } from '../format'
import { groupKey, spaceHref } from '../routes'
import { TagBadges } from './TagBadges'

const covers = ['ai', 'food', 'science', 'news', 'fitness', 'it'] as const
const coverByTopic: [RegExp, (typeof covers)[number]][] = [
  [/ед[аы]|питани|рецепт|кухн|кулинар/i, 'food'],
  [/трениров|спорт|фитнес|здоров/i, 'fitness'],
  [/политик|обществ|новост/i, 'news'],
  [/технолог|(^|\s)it(\s|$)|программ/i, 'it'],
  [/наук|образован/i, 'science'],
]

/** Обложка по теме подборки, а если тема незнакомая — постоянная по её номеру. */
function coverOf({ id, name }: Group) {
  const known = coverByTopic.find(([pattern]) => pattern.test(name))
  if (known) return known[1]
  let hash = 0
  for (const char of String(id)) hash = (hash * 31 + char.charCodeAt(0)) >>> 0
  return covers[hash % covers.length]
}

export function SpaceCard({ space, tags }: { space: Group; tags: readonly Tag[] }) {
  return (
    <a className="space-card" href={spaceHref(groupKey(space))}>
      <div className="space-card__header">
        <h2>{space.name}</h2>
        <TagBadges tags={tags.filter(({ id }) => space.tag_ids.includes(id))} limit={3} />
      </div>
      <img className="space-card__cover" src={`/assets/spaces/${coverOf(space)}.svg`} alt="" loading="lazy" />
      <p>{videosCount(space.clips)}{space.kind === 'manual' ? ' · ваша подборка' : ''}</p>
    </a>
  )
}
