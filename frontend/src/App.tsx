import { useEffect, useState } from 'react'
import { getSession, startDemo } from './api'
import { AuthPage } from './auth/AuthPage'
import { CheckEmailPage, ConfirmEmailPage, ForgotPasswordPage, ResetPasswordPage } from './auth/PasswordRecovery'
import { AppNavigation, type Section } from './components/AppNavigation'
import { Loading } from './components/Status'
import { AddPage } from './pages/AddPage'
import { HomePage } from './pages/HomePage'
import { SearchResultsPage } from './pages/SearchResultsPage'
import { SpacePage } from './pages/SpacePage'
import { SpacesPage } from './pages/SpacesPage'
import { VideoPage } from './pages/VideoPage'
import { ProfilePage } from './profile/ProfilePage'
import { idFromPath, safeNext } from './routes'

function Redirect({ to }: { to: string }) {
  useEffect(() => window.location.replace(to), [to])
  return null
}

/** Без входа открывается демо-коллекция, если она включена на сервере; иначе — страница входа. */
function DemoEntry({ login }: { login: string }) {
  const [ready, setReady] = useState(false)
  useEffect(() => {
    startDemo().then((started) => started ? setReady(true) : window.location.replace(login))
  }, [login])
  return ready ? <App /> : <Loading />
}

function renderPage(pathname: string, params: URLSearchParams) {
  const query = params.get('q')?.trim() ?? ''
  const spaceId = params.get('space') ?? undefined
  if (pathname.startsWith('/videos')) return <VideoPage id={idFromPath(pathname, 'videos')} query={query} spaceId={spaceId} />
  if (pathname === '/spaces') return <SpacesPage />
  if (pathname.startsWith('/spaces/')) return <SpacePage id={idFromPath(pathname, 'spaces')} />
  if (pathname === '/search') return <SearchResultsPage query={query} spaceId={spaceId} />
  if (pathname === '/add') return <AddPage shared={[params.get('url'), params.get('text'), params.get('title')].filter(Boolean).join('\n')} />
  if (pathname === '/profile') return <ProfilePage />
  if (pathname === '/') return <HomePage />
  return (
    <main className="home">
      <div className="state"><h1>Страница не найдена</h1><a className="button" href="/">На главную</a></div>
    </main>
  )
}

export default function App() {
  const { pathname: rawPath, search } = window.location
  const pathname = rawPath.replace(/\/+$/, '') || '/'
  const params = new URLSearchParams(search)

  if (pathname === '/forgot-password') return <ForgotPasswordPage />
  if (pathname === '/check-email') return <CheckEmailPage />
  if (pathname === '/reset-password') return <ResetPasswordPage />
  if (pathname === '/confirm-email') return <ConfirmEmailPage />
  if (pathname === '/login' || pathname === '/register') {
    const next = safeNext(params.get('next'))
    if (getSession()) return <Redirect to={next} />
    return <AuthPage mode={pathname === '/login' ? 'login' : 'register'} next={next} />
  }
  if (!getSession()) {
    return <DemoEntry login={pathname === '/' ? '/login' : `/login?${new URLSearchParams({ next: rawPath + search })}`} />
  }

  const inSpaces = pathname.startsWith('/spaces') ||
    (pathname.startsWith('/videos/') && params.has('space') && !params.has('q'))
  const section: Section = pathname === '/profile' ? 'profile' : pathname === '/add' ? 'add' : inSpaces ? 'spaces' : 'home'
  return (
    <>
      <AppNavigation section={section} />
      {renderPage(pathname, params)}
    </>
  )
}
