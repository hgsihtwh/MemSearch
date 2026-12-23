import type { ReactElement } from 'react'

type VideoGridProps = {
  children: ReactElement[]
  columns: number
}

export function VideoGrid({ children, columns }: VideoGridProps) {
  const groups: ReactElement[][] = Array.from({ length: columns }, () => [])
  children.forEach((card, index) => groups[index % columns].push(card))

  return (
    <div className="video-grid">
      {groups.map((group, index) => (
        <div className="video-grid__column" key={index}>
          {group}
        </div>
      ))}
    </div>
  )
}
