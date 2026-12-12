import PropTypes from 'prop-types'
import { useTranslation } from 'react-i18next'

/**
 * Tells the reader the primary model had hit its usage limit and the fallback model wrote
 * this postmortem. Web only: exports leave it out. Renders nothing otherwise.
 */
export function ModelFallbackNotice({ used }) {
  const { t } = useTranslation()
  if (used !== true) return null

  return (
    <aside className="max-w-[64ch] space-y-2 border-l-2 border-border pl-4" aria-labelledby="fallback-h">
      <h2 id="fallback-h" className="caps text-text">{t('fallback.title')}</h2>
      <p className="text-[15px] leading-relaxed text-muted">{t('fallback.body')}</p>
    </aside>
  )
}

ModelFallbackNotice.propTypes = {
  used: PropTypes.bool,
}
