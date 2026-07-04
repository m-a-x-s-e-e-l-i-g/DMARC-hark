export const DATE_RANGE_PRESETS = {
  '7d': 7,
  '30d': 30,
  custom: null,
}

function startOfDayTimestamp(dateString) {
  if (!dateString) {
    return null
  }

  const date = new Date(`${dateString}T00:00:00`)
  if (Number.isNaN(date.getTime())) {
    return null
  }

  return Math.floor(date.getTime() / 1000)
}

function endOfDayTimestamp(dateString) {
  if (!dateString) {
    return null
  }

  const date = new Date(`${dateString}T23:59:59`)
  if (Number.isNaN(date.getTime())) {
    return null
  }

  return Math.floor(date.getTime() / 1000)
}

function isoDateFromDate(date) {
  return date.toISOString().slice(0, 10)
}

export function defaultDateRangeState() {
  return {
    preset: '30d',
    customStart: '',
    customEnd: '',
  }
}

export function normalizeDateRangeState(value) {
  const defaults = defaultDateRangeState()
  const input = value && typeof value === 'object' ? value : {}

  const preset = Object.prototype.hasOwnProperty.call(DATE_RANGE_PRESETS, input.preset)
    ? input.preset
    : defaults.preset

  return {
    preset,
    customStart: typeof input.customStart === 'string' ? input.customStart : defaults.customStart,
    customEnd: typeof input.customEnd === 'string' ? input.customEnd : defaults.customEnd,
  }
}

export function resolveDateRange(state) {
  const now = new Date()
  const normalized = normalizeDateRangeState(state)

  if (normalized.preset === 'custom') {
    const startTs = startOfDayTimestamp(normalized.customStart)
    const endTs = endOfDayTimestamp(normalized.customEnd)

    return {
      ...normalized,
      label: normalized.customStart && normalized.customEnd
        ? `${normalized.customStart} to ${normalized.customEnd}`
        : 'Custom range',
      startTs,
      endTs,
      valid: startTs !== null && endTs !== null && startTs <= endTs,
      isCustom: true,
    }
  }

  const days = DATE_RANGE_PRESETS[normalized.preset] ?? 30
  const startDate = new Date(now)
  startDate.setHours(0, 0, 0, 0)
  startDate.setDate(startDate.getDate() - (days - 1))

  const endDate = new Date(now)
  endDate.setHours(23, 59, 59, 999)

  return {
    ...normalized,
    label: `Last ${days} days`,
    startTs: Math.floor(startDate.getTime() / 1000),
    endTs: Math.floor(endDate.getTime() / 1000),
    valid: true,
    isCustom: false,
    customStart: normalized.customStart || isoDateFromDate(startDate),
    customEnd: normalized.customEnd || isoDateFromDate(endDate),
  }
}

export function extractLatestReportTimestamp(latestReport) {
  if (!latestReport || typeof latestReport !== 'object') {
    return null
  }

  const end = Number(latestReport.date_end)
  const begin = Number(latestReport.date_begin)

  if (Number.isFinite(end) && end > 0) {
    return end
  }

  if (Number.isFinite(begin) && begin > 0) {
    return begin
  }

  return null
}

export function isTimestampInDateRange(timestamp, dateRange) {
  const ts = Number(timestamp)
  if (!Number.isFinite(ts) || ts <= 0) {
    return false
  }

  const startTs = Number(dateRange?.startTs)
  const endTs = Number(dateRange?.endTs)
  if (!Number.isFinite(startTs) || !Number.isFinite(endTs)) {
    return true
  }

  return ts >= startTs && ts <= endTs
}

export function parseTrendDateToTimestamp(dateText) {
  if (typeof dateText !== 'string' || dateText.trim() === '') {
    return null
  }

  const date = new Date(`${dateText}T12:00:00`)
  if (Number.isNaN(date.getTime())) {
    return null
  }

  return Math.floor(date.getTime() / 1000)
}
