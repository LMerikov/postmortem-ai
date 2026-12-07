import PropTypes from 'prop-types'
import { useTranslation } from 'react-i18next'
import { SeverityBadge } from '../Postmortem/SeverityBadge'

const REPO_URL = 'https://github.com/LMerikov/postmortem-ai#quick-start'

/**
 * Demo mode: the server only analyzes the bundled fictional incidents, so the
 * page says so and offers them as one-click choices. Picking one loads its log;
 * generating still goes through the normal flow (result, history, exports).
 */
export function DemoPanel({ examples, onPick, selectedLogs = '' }) {
  const { t, i18n } = useTranslation()
  const lang = i18n.language === 'en' ? 'en' : 'es'

  return (
    <section className="mb-4 border border-line/70 bg-input" aria-labelledby="demo-title">
      <div className="space-y-1.5 border-b border-border px-4 py-3">
        <p id="demo-title" className="caps-lg">{t('demo.title')}</p>
        <p className="text-[13px] leading-relaxed text-muted">
          {t('demo.notice')}{' '}
          <a href={REPO_URL} target="_blank" rel="noreferrer" className="text-text underline underline-offset-4 hover:no-underline">
            {t('demo.install')}
          </a>
        </p>
      </div>
      <ul className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3">
        {examples.map((ex) => {
          const selected = selectedLogs.trim() === ex.logs.trim()
          return (
            <li key={ex.id} className="border-b border-border sm:border-r">
              <button
                type="button"
                onClick={() => onPick(ex.logs)}
                aria-pressed={selected}
                className={`flex h-full w-full items-start gap-3 px-4 py-3 text-left text-sm transition-colors duration-150 hover:bg-subtle ${selected ? 'bg-subtle' : ''}`}
              >
                <SeverityBadge severity={ex.severity} />
                <span className="leading-snug">{ex.title[lang] || ex.title.es}</span>
              </button>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

DemoPanel.propTypes = {
  examples: PropTypes.arrayOf(PropTypes.shape({
    id: PropTypes.string.isRequired,
    logs: PropTypes.string.isRequired,
    severity: PropTypes.string.isRequired,
    title: PropTypes.objectOf(PropTypes.string).isRequired,
  })).isRequired,
  onPick: PropTypes.func.isRequired,
  selectedLogs: PropTypes.string,
}
