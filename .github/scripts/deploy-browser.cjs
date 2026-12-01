const { chromium } = require('playwright');
const { readFileSync } = require('node:fs');
(async () => {
  const config = JSON.parse(readFileSync(process.env.DEPLOY_CONFIG, 'utf8'));
  const bypass = config.bypass_secret_name ? (process.env.VERCEL_BYPASS_SECRET || '').trim() : '';
  if (config.bypass_secret_name && !bypass) throw new Error(`${config.bypass_secret_name} is empty after trimming whitespace`);
  if (bypass && !/^[\x21-\x7e]+$/.test(bypass)) {
    throw new Error(`${config.bypass_secret_name} contains characters that cannot be used in an authentication header`);
  }
  const browser = await chromium.launch({ headless: true });
  try {
    const context = await browser.newContext();
    if (bypass) {
      // The one request is restricted to the preview URL and does not follow redirects.
      // The bypass cookie is shared between context.request and the browser page.
      const response = await context.request.get(process.env.FRONTEND_URL, {
        headers: { 'x-vercel-protection-bypass': bypass, 'x-vercel-set-bypass-cookie': 'true' },
        maxRedirects: 0,
        timeout: 30000,
      });
      const status = response.status();
      if (status < 200 || status >= 400) throw new Error(`Vercel bypass request failed: HTTP ${status}`);
    }
    const page = await context.newPage();
    await page.goto(process.env.FRONTEND_URL, { waitUntil: 'domcontentloaded', timeout: 30000 });
    await page.getByRole('heading', { name: config.verification.heading, exact: true }).waitFor({ timeout: 30000 });
    console.log('Chromium: 指定された画面の見出しを確認');
  } finally {
    await browser.close();
  }
})().catch((error) => { console.error(error.message); process.exitCode = 1; });
