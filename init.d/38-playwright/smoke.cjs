'use strict';
// This owned CLI exercise runs inside the same mount closure as MCP.
const { chromium, firefox, webkit } = require(process.argv[2]);
const name = process.argv[3];
(async () => {
  const browser = await ({ chromium, firefox, webkit })[name].launch({
    headless: true, chromiumSandbox: true, executablePath: process.argv[4],
  });
  try {
    const page = await browser.newPage();
    await page.setContent('<title>bootstrap smoke</title><button onclick="this.textContent=\'clicked\'">click</button>');
    await page.getByRole('button').click();
    if (await page.getByRole('button').textContent() !== 'clicked')
      throw new Error('interaction failed');
    const image = await page.screenshot();
    if (!image.length) throw new Error('empty screenshot');
    console.log(JSON.stringify({ browser: name, title: await page.title(), screenshotBytes: image.length }));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error.message); process.exitCode = 1; });
