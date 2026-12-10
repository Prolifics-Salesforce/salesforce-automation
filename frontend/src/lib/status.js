import {
  Ban, CircleAlert, CircleCheck, CircleSlash, CircleX, Clock, Loader,
} from 'lucide-react'

// Every status carries an icon + label so meaning never relies on color.
export const RUN_STATUS = {
  passed:   { label: 'Passed',    tone: 'passed',  Icon: CircleCheck },
  failed:   { label: 'Failed',    tone: 'failed',  Icon: CircleX },
  error:    { label: 'Error',     tone: 'error',   Icon: CircleAlert },
  timeout:  { label: 'Timed out', tone: 'failed',  Icon: Clock },
  no_tests: { label: 'No tests',  tone: 'neutral', Icon: CircleSlash },
  aborted:  { label: 'Aborted',   tone: 'neutral', Icon: Ban },
  running:  { label: 'Running',   tone: 'running', Icon: Loader, spin: true },
}

export const TEST_OUTCOME = {
  passed:  { label: 'Passed',  tone: 'passed',  Icon: CircleCheck },
  failed:  { label: 'Failed',  tone: 'failed',  Icon: CircleX },
  error:   { label: 'Error',   tone: 'error',   Icon: CircleAlert },
  skipped: { label: 'Skipped', tone: 'skipped', Icon: CircleSlash },
}

export const SERIES = [
  { key: 'passed', label: 'Passed', color: 'var(--mark-passed)' },
  { key: 'failed', label: 'Failed', color: 'var(--mark-failed)' },
  { key: 'errors_count', label: 'Error', color: 'var(--mark-error)' },
  { key: 'skipped', label: 'Skipped', color: 'var(--mark-skipped)' },
]
