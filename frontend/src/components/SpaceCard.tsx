import type { Group, Tag } from '../api'
import { videosCount } from '../format'
import { groupKey, spaceHref } from '../routes'
import { Cover } from './Cover'
import { TagBadges } from './TagBadges'

export function SpaceCard({ space, tags }: { space: Group; tags: readonly Tag[] }) {
  const previews = space.preview_urls?.slice(0, 4) ?? []
  return (
    <a className="space-card" href={spaceHref(groupKey(space))}>
      <div className="space-card__header">
        <h2>{space.name}</h2>
        <TagBadges tags={tags.filter(({ id }) => space.tag_ids.includes(id))} limit={3} />
      </div>
      <div className={`space-card__cover space-card__cover--${previews.length || 1}`}>
        {previews.length ? previews.map((url) => <Cover key={url} src={url} className="space-card__image" />)
          : <Cover className="space-card__image" />}
      </div>
      <p>{videosCount(space.clips)}{space.kind === 'manual' ? ' · ваша подборка' : ''}</p>
    </a>
  )
}
