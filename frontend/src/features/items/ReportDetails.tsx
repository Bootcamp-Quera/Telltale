import type { DriverReport } from '../../lib/types'

export function displayDate(value: string) {
  return new Date(value).toLocaleString('fa-IR')
}

/** What the driver said. Agents only, because it includes the private mark. */
export default function ReportDetails({ report }: { report: DriverReport }) {
  return (
    <>
      <p>{report.description}</p>
      <small>
        خودرو: {report.vehicle.model} · {report.vehicle.plate} ·{' '}
        {report.vehicle.color}
      </small>
      <small>
        محل: {report.found_location} · زمان: {displayDate(report.found_at)}
      </small>
      <p>نشانهٔ خصوصی: {report.private_mark}</p>
    </>
  )
}
