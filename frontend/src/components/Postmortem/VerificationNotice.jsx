import PropTypes from 'prop-types'
import { useTranslation } from 'react-i18next'

/**
 * What the backend removed because it was not in the logs (services/verification.py),
 * and the versions or times the text still mentions without support in the logs.
 * Renders nothing for postmortems that were not checked or had nothing to report.
 */
export function VerificationNotice({ verification }) {
  const { t } = useTranslation()
  if (!verification || typeof verification !== 'object') return null
  const removed = verification.removed || {}
  const count = Number(verification.removed_count) || 0
  const mentions = Array.isArray(verification.unverified_mentions) ? verification.unverified_mentions : []
  if (!count && !mentions.length) return null

  const quotes = [...(removed.evidence_lines || []), ...(removed.root_cause_evidence || [])]
  const events = removed.timeline || []
  const actions = removed.actions_taken || []

  return (
    <aside className="max-w-[64ch] space-y-3 border-l-2 border-fac-yellow pl-4" aria-labelledby="verification-h">
      <h2 id="verification-h" className="caps text-text">
        {count ? t('verification.removedTitle', { count }) : t('verification.mentionsTitle')}
      </h2>
      {count > 0 && (
        <p className="text-[15px] leading-relaxed text-muted">
          {t('verification.removedBody')}
          {verification.confidence_capped_from && (
            <> {t('verification.confidenceCapped', { from: verification.confidence_capped_from })}</>
          )}
        </p>
      )}
      {mentions.length > 0 && (
        <p className="text-[15px] leading-relaxed text-muted">
          {t('verification.mentionsBody')}{' '}
          <span className="font-mono text-[13px] text-text">{mentions.join(', ')}</span>
        </p>
      )}
      {count > 0 && (
        <details className="text-[14px] leading-relaxed text-muted">
          <summary className="cursor-pointer text-text underline underline-offset-4 hover:no-underline">
            {t('verification.showRemoved')}
          </summary>
          <dl className="mt-3 space-y-3">
            {quotes.length > 0 && (
              <div>
                <dt className="caps text-text">{t('verification.quotes')}</dt>
                {quotes.map((q, i) => <dd key={`q${i}`} className="break-words font-mono text-[13px]">{String(q)}</dd>)}
              </div>
            )}
            {events.length > 0 && (
              <div>
                <dt className="caps text-text">{t('verification.events')}</dt>
                {events.map((e, i) => (
                  <dd key={`e${i}`} className="break-words"><span className="font-mono text-[13px]">{String(e?.time ?? '')}</span> {String(e?.event ?? '')}</dd>
                ))}
              </div>
            )}
            {actions.length > 0 && (
              <div>
                <dt className="caps text-text">{t('verification.actions')}</dt>
                {actions.map((a, i) => <dd key={`a${i}`} className="break-words">{String(a)}</dd>)}
              </div>
            )}
          </dl>
        </details>
      )}
    </aside>
  )
}

VerificationNotice.propTypes = {
  verification: PropTypes.shape({
    removed: PropTypes.object,
    removed_count: PropTypes.number,
    unverified_mentions: PropTypes.array,
    confidence_capped_from: PropTypes.string,
  }),
}
