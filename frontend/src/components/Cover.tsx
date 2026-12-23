import { useState } from 'react'

export function Cover({ src, className }: { src?: string | null; className: string }) {
  const [broken, setBroken] = useState(false)
  if (!src || broken) return <span className={`${className} cover-empty`} aria-hidden="true">M</span>
  return <img className={className} src={src} alt="" loading="lazy" onError={() => setBroken(true)} />
}
