import PropTypes from 'prop-types'
import { useTranslation } from 'react-i18next'

/**
 * Tells the reader the model did not see the whole log: it was too long for the model's
 * limit and the backend sent a reduced version (services/log_reduction.py).
 * Renders nothing when the log was sent whole.
 */
export function InputReductionNotice({ reduction }) {
  const { t } = useTranslation()
  if (!reduction || typeof reduction !== 'object') return null
  const original = Number(reduction.original_lines) || 0
  const sent = Number(reduction.sent_lines) || 0
  if (!original) return null
  const collapsed = Number(reduction.collapsed_lines) || 0
  const omitted = Number(reduction.omitted_lines) || 0
  const signal = Number(reduction.signal_lines) || 0
  const signalSent = Number(reduction.signal_lines_sent) || 0

  return (
    <aside className="max-w-[64ch] space-y-2 border-l-2 border-border pl-4" aria-labelledby="reduction-h">
      <h2 id="reduction-h" className="caps text-text">{t('reduction.title')}</h2>
      <p className="text-[15px] leading-relaxed text-muted">
        {t('reduction.body', { original, sent })}
        {collapsed > 0 && <> {t('reduction.collapsed', { count: collapsed })}</>}
        {omitted > 0 && <> {t('reduction.omitted', { count: omitted })}</>}
      </p>
      {signal > 0 && (
        <p className={`text-[15px] leading-relaxed ${signalSent < signal ? 'text-text' : 'text-muted'}`}>
          {signalSent < signal
            ? t('reduction.signalPartial', { sent: signalSent, total: signal })
            : t('reduction.signalAll', { count: signal })}
        </p>
      )}
    </aside>
  )
}

InputReductionNotice.propTypes = {
  reduction: PropTypes.shape({
    original_lines: PropTypes.number,
    sent_lines: PropTypes.number,
    collapsed_lines: PropTypes.number,
    omitted_lines: PropTypes.number,
    signal_lines: PropTypes.number,
    signal_lines_sent: PropTypes.number,
  }),
}
