import { useEffect, useState } from 'react'

/** The passenger's pages. They live in the URL hash, so a refresh keeps the page. */
export type Route =
  | { page: 'trips' }
  | { page: 'reports'; caseId: number | null; tripId: number | null }

export const tripsPath = '#/trips'
export const reportsPath = '#/reports'
export const casePath = (caseId: number) => `#/reports/${caseId}`
export const newReportPath = (tripId: number) => `#/reports/new/${tripId}`

function parse(hash: string): Route {
  const match = hash.match(/^#\/reports(?:\/(new\/)?(\d+))?$/)
  if (!match) return { page: 'trips' }
  const id = match[2] ? Number(match[2]) : null
  return match[1]
    ? { page: 'reports', caseId: null, tripId: id }
    : { page: 'reports', caseId: id, tripId: null }
}

export function navigate(path: string) {
  window.location.hash = path
}

export function useRoute(): Route {
  const [hash, setHash] = useState(window.location.hash)
  useEffect(() => {
    const onChange = () => setHash(window.location.hash)
    window.addEventListener('hashchange', onChange)
    return () => window.removeEventListener('hashchange', onChange)
  }, [])
  return parse(hash)
}
