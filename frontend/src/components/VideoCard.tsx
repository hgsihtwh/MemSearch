import type { ReactNode } from 'react'
import type { Clip, SearchHit } from '../api'
import { formatTimestamp, platformNames, sourceNames, statusNames } from '../format'
import { videoHref } from '../routes'
import { Cover } from './Cover'
import { TagBadges } from './TagBadges'

type VideoCardProps = {
  video: Clip
  match?: SearchHit['match']
  query?: string
  spaceId?: string
  children?: ReactNode
}

export function VideoCard({ video, match, query, spaceId, children }: VideoCardProps) {
  const title = video.title || video.author || 'Ролик без названия'
  const start = match?.start ?? null

  return (
    <article className="video-card">
      <a className="video-card__link" href={videoHref(video.id, { query, spaceId })} aria-label={title}>
        <div className="video-card__cover">
          <Cover className="video-card__image" src={video.thumbnail_url} />
          <span className="video-card__platform">
            <img src={`/assets/${video.platform}.svg`} alt="" />
            {platformNames[video.platform]}
          </span>
          <TagBadges tags={video.tags} limit={1} className="video-card__tags" />
          {start !== null ? (
            <time className="tag video-card__match-time" dateTime={`PT${start}S`}>{formatTimestamp(start)}</time>
          ) : video.status !== 'ready' ? (
            <span className={`tag video-card__match-time ${video.status === 'failed' ? 'tag--error' : 'tag--brand'}`}>
              {statusNames[video.status]}
            </span>
          ) : video.duration != null && <span className="video-card__duration">{formatTimestamp(video.duration)}</span>}
        </div>
        <h3 title={title}>{title}</h3>
      </a>
      {match && (
        <ul className="video-card__matches" aria-label="Почему найден">
          <li>
            <span className="video-card__source">{sourceNames[match.source]}</span>
            {match.quote && <q>{match.quote}</q>}
          </li>
        </ul>
      )}
      {children}
    </article>
  )
}
