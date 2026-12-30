import { useState } from 'react'
import Login from '../features/auth/Login'
import { useSession } from '../features/auth/useSession'
import Passenger from '../features/chat/Passenger'
import Items from '../features/items/Items'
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

type AgentPage = 'panel' | 'items'

export default function App() {
  const [agentPage, setAgentPage] = useState<AgentPage>('panel')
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
      {user.role === 'agent' && (
        <nav
          className='tabs'
          aria-label='بخش‌های کارشناس'
          style={{ justifyContent: 'center', margin: '14px auto 0' }}
        >
          <button
            className={agentPage === 'panel' ? 'tab active' : 'tab'}
            type='button'
            aria-current={agentPage === 'panel' ? 'page' : undefined}
            onClick={() => setAgentPage('panel')}
          >
            پنل پشتیبانی
          </button>
          <button
            className={agentPage === 'items' ? 'tab active' : 'tab'}
            type='button'
            aria-current={agentPage === 'items' ? 'page' : undefined}
            onClick={() => setAgentPage('items')}
          >
            وسایل پیدا شده
          </button>
        </nav>
      )}
      {user.role === 'agent' ? (
        agentPage === 'panel' ? (
          <Panel key={user.id} user={user} />
        ) : (
          <Items key={user.id} user={user} />
        )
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
