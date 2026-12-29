import Login from '../features/auth/Login'
import { useSession } from '../features/auth/useSession'
import Passenger from '../features/chat/Passenger'
import Panel from '../features/panel/Panel'
import TripsPage from '../features/trips/TripsPage'
import type { User } from '../lib/types'
import {
  casePath,
  navigate,
  newReportPath,
  reportsPath,
  tripsPath,
  useRoute,
} from './route'

const openTrips = () => navigate(tripsPath)
const openCase = (caseId: number) => navigate(casePath(caseId))

export default function App() {
  const session = useSession({ onAccountChange: openTrips })
  const { user } = session

  if (session.loading) return <main className='center'>در حال بارگذاری…</main>
  if (session.loadError)
    return (
      <main className='center'>
        <div className='stack' role='alert'>
          <p className='error'>{session.loadError}</p>
          <button onClick={() => void session.retry()}>تلاش دوباره</button>
          <button
            className='ghost'
            onClick={() => {
              session.logout()
              openTrips()
            }}
          >
            خروج
          </button>
        </div>
      </main>
    )
  if (!user) return <Login onLogin={session.login} notice={session.notice} />

  return (
    <div className='shell'>
      <header className='topbar'>
        <div className='brand'>
          telltale<span>●</span>
        </div>
        <div>
          {user.display_name}{' '}
          <small>{user.role === 'agent' ? 'کارشناس پشتیبانی' : 'مسافر'}</small>
        </div>
        <button
          className='ghost'
          onClick={() => {
            session.logout()
            openTrips()
          }}
        >
          خروج
        </button>
      </header>
      {user.role === 'agent' ? (
        <Panel key={user.id} user={user} />
      ) : (
        <PassengerPages key={user.id} user={user} />
      )}
    </div>
  )
}

function PassengerPages({ user }: { user: User }) {
  const route = useRoute()
  const links = [
    { href: tripsPath, label: 'سفرهای من', current: route.page === 'trips' },
    {
      href: reportsPath,
      label: 'گزارش‌ها و گفت‌وگو',
      current: route.page === 'reports',
    },
  ]
  return (
    <>
      <nav
        aria-label='صفحه‌ها'
        className='mx-auto flex max-w-[1200px] gap-6 px-6 pt-5 text-sm font-bold'
      >
        {links.map((link) => (
          <a
            key={link.href}
            href={link.href}
            aria-current={link.current ? 'page' : undefined}
            className={`border-b-2 pb-2 ${
              link.current
                ? 'border-[#3158d8] text-[#3158d8]'
                : 'border-transparent text-[#59647b]'
            }`}
          >
            {link.label}
          </a>
        ))}
      </nav>
      {route.page === 'trips' ? (
        <TripsPage casePath={casePath} newReportPath={newReportPath} />
      ) : (
        <Passenger
          user={user}
          caseId={route.caseId}
          initialTripId={route.tripId}
          onOpenCase={openCase}
        />
      )}
    </>
  )
}
