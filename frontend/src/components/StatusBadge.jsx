import { CircleSlash } from 'lucide-react'
import { RUN_STATUS, TEST_OUTCOME } from '../lib/status'

export default function StatusBadge({ status, kind = 'run', size }) {
  const map = kind === 'run' ? RUN_STATUS : TEST_OUTCOME
  const meta = map[status] || { label: status ? String(status) : 'Not run', tone: 'neutral', Icon: CircleSlash }
  const { Icon } = meta
  return (
    <span className={`badge ${meta.tone} ${size === 'lg' ? 'lg' : ''}`}>
      <Icon size={size === 'lg' ? 15 : 13} className={meta.spin ? 'spin' : undefined} aria-hidden="true" />
      {meta.label}
    </span>
  )
}
