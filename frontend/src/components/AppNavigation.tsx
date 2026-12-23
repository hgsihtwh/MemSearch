export type Section = 'home' | 'spaces' | 'profile' | 'add'

const links: { section: Section; href: string; label: string }[] = [
  { section: 'home', href: '/', label: 'Главная' },
  { section: 'spaces', href: '/spaces', label: 'Подборки' },
  { section: 'profile', href: '/profile', label: 'Профиль' },
  { section: 'add', href: '/add', label: 'Добавить' },
]

function Icon({ children }: { children: React.ReactNode }) {
  return (
    <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      {children}
    </svg>
  )
}

export function AppNavigation({ section }: { section: Section }) {
  return (
    <header>
      <div className="rail">
        <a className="brand" href="/" aria-label="MemSearch, на главную">MemSearch</a>
        <a className="rail__add" href="/add" aria-label="Добавить ролики" title="Добавить ролики" aria-current={section === 'add' ? 'page' : undefined}>
          <Icon><path d="M12 5v14M5 12h14" /></Icon>
        </a>
        <a href="/profile" aria-label="Настройки" title="Настройки">
          <Icon><circle cx="12" cy="12" r="3" /><path d="M12 3v2.5M12 18.5V21M3 12h2.5M18.5 12H21M5.6 5.6l1.8 1.8M16.6 16.6l1.8 1.8M18.4 5.6l-1.8 1.8M7.4 16.6l-1.8 1.8" /></Icon>
        </a>
      </div>
      <div className="app-header">
        <nav className="app-nav" aria-label="Основная навигация">
          {links.map((link) => (
            <a
              key={link.section}
              className={link.section === 'add' ? 'app-nav__add' : undefined}
              href={link.href}
              aria-current={section === link.section ? 'page' : undefined}
            >
              <img src={`/assets/spaces/nav-${link.section}.svg`} alt="" width={20} height={20} />
              {link.label}
            </a>
          ))}
        </nav>
      </div>
    </header>
  )
}
