import { execFileSync } from 'node:child_process'
import { readFile } from 'node:fs/promises'
import { test, expect } from '@playwright/test'

test('a malformed saved model answer renders and exports both formats', async ({ page }, testInfo) => {
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  const savedId = '33333333-3333-4333-8333-333333333333'
  const historyResponse = page.waitForResponse(response => response.url().endsWith(`/api/postmortems/${savedId}`))
  await page.goto(`/result/${savedId}`)
  const saved = await (await historyResponse).json()
  expect(saved.data.severity).toBe('P3')
  expect(saved.data.impact.services_affected).toEqual(['orders-api'])
  expect(saved.data.actions_taken).toEqual(['Restarted orders-api'])
  await expect(page.getByRole('heading', { name: 'Malformed saved incident', exact: true })).toBeVisible()
  await expect(page.locator('#impact')).toContainText('orders-api')

  const exports = page.locator('header').filter({ has: page.getByRole('button', { name: 'Markdown', exact: true }) })
  for (const [format, label] of [['md', 'Markdown'], ['pdf', 'PDF']]) {
    const downloadPromise = page.waitForEvent('download')
    await exports.getByRole('button', { name: label, exact: true }).click()
    const download = await downloadPromise
    const path = testInfo.outputPath(`malformed.${format}`)
    await download.saveAs(path)
    const text = format === 'pdf'
      ? execFileSync('pdftotext', [path, '-'], { encoding: 'utf8' }).replace(/\s+/g, ' ')
      : await readFile(path, 'utf8')
    expect(text).toContain('Malformed saved incident')
    expect(text).toContain('Restarted orders-api')
    expect(text).toContain('Check pool limits')
    expect(text).not.toContain('unexpected')
  }
  expect(errors).toEqual([])
})
