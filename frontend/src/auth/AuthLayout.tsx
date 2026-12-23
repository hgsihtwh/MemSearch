import type { ReactNode } from 'react'
import styles from './auth.module.css'

function Brand() {
  return (
    <div className={styles.brand}>
      <span className={styles.mark} aria-hidden="true">M</span>
      MemSearch
    </div>
  )
}

export function AuthLayout({
  children,
  recovery = false,
}: {
  children: ReactNode
  recovery?: boolean
}) {
  return (
    <div className={recovery ? `${styles.layout} ${styles.recovery}` : styles.layout}>
      <main className={styles.main}>
        <div className={styles.card}>
          <div className={styles.mobileBrand}><Brand /></div>
          {children}
        </div>
      </main>
    </div>
  )
}
