import { execFileSync } from 'node:child_process'
import { readFile } from 'node:fs/promises'
import { test, expect } from '@playwright/test'

// Literal expectations keep this independent of both browser and server formatters.
const zones = [
  ['UTC', 0, 0, '2026-07-04 01:30 (UTC+00:00)', '2026-12-01 23:30 (UTC+00:00)'],
  ['America/Santiago', -240, -180, '2026-07-03 21:30 (UTC-04:00)', '2026-12-01 20:30 (UTC-03:00)'],
  ['America/Asuncion', -180, -180, '2026-07-03 22:30 (UTC-03:00)', '2026-12-01 20:30 (UTC-03:00)'],
  ['Asia/Kolkata', 330, 330, '2026-07-04 07:00 (UTC+05:30)', '2026-12-02 05:00 (UTC+05:30)'],
  ['Pacific/Chatham', 765, 825, '2026-07-04 14:15 (UTC+12:45)', '2026-12-02 13:15 (UTC+13:45)'],
  ['Pacific/Kiritimati', 840, 840, '2026-07-04 15:30 (UTC+14:00)', '2026-12-02 13:30 (UTC+14:00)'],
]

for (const [timezoneId, summerOffset, winterOffset, summerTime, winterTime] of zones) {
  test.describe(timezoneId, () => {
    test.use({ timezoneId })

    for (const [season, id, offset, expectedTime] of [
      ['summer', '11111111-1111-4111-8111-111111111111', summerOffset, summerTime],
      ['winter', '22222222-2222-4222-8222-222222222222', winterOffset, winterTime],
    ]) {
      test(`${season} saved time appears in Markdown and PDF downloads`, async ({ page }, testInfo) => {
        // Export time is deliberately unrelated to either saved creation time.
        await page.clock.setFixedTime(new Date('2027-01-15T12:00:00Z'))
        await page.goto(`/result/${id}`)
        const exports = page.locator('header').filter({ has: page.getByRole('button', { name: 'Markdown', exact: true }) })
        await expect(exports.getByRole('button', { name: 'Markdown', exact: true })).toBeVisible()

        for (const [format, extension] of [['markdown', 'md'], ['pdf', 'pdf']]) {
          const responsePromise = page.waitForResponse(response =>
            response.url().endsWith(`/api/export/${format}`) && response.request().method() === 'POST')
          const downloadPromise = page.waitForEvent('download')
          await exports.getByRole('button', { name: format === 'pdf' ? 'PDF' : 'Markdown', exact: true }).click()
          const response = await responsePromise
          expect(response.ok()).toBe(true)
          expect(response.request().postDataJSON()).toMatchObject({
            postmortem_id: id, utc_offset: offset,
          })
          const download = await downloadPromise
          expect(download.suggestedFilename()).toMatch(new RegExp(`\\.${extension}$`))
          const path = testInfo.outputPath(`export.${extension}`)
          await download.saveAs(path)
          const text = format === 'pdf'
            ? execFileSync('pdftotext', [path, '-'], { encoding: 'utf8' }).replace(/\s+/g, ' ')
            : await readFile(path, 'utf8')
          expect(text).toContain(format === 'pdf'
            ? `Generated ${expectedTime}` : `**Generated:** ${expectedTime}`)
        }
      })
    }
  })
}
