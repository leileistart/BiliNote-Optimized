/* 用最新前端界面（vite dev @3015 + 本机后端 8483 真实数据）重新渲染 README 展示截图 */
const { chromium } = require('playwright');

const BASE = 'http://localhost:3015';
const DOC_ID = 'c1828a8b-a98e-45e6-a65c-262b700bb3b0';
const OUT = 'D:/个人/2026-个人项目/01-编程解码/11-Pageboy/docs/showcase/assets/';

async function newPage(ctx, theme) {
  const page = await ctx.newPage();
  await page.addInitScript((t) => {
    localStorage.setItem('pageboy-onboarded', '1');
    localStorage.setItem('pageboy-theme', t);
  }, theme);
  return page;
}

async function goto(page, url) {
  await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 });
  // vite dev 按需编译 + 首屏拉数据，给足固定等待
  await page.waitForTimeout(7000);
}

async function settle(page) {
  await page.waitForLoadState('domcontentloaded').catch(() => {});
  await page.waitForTimeout(2500);
}

(async () => {
  const browser = await chromium.launch({ headless: true, channel: 'msedge' });
  const ctx = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 2,
  });

  // 1. 首页（浅色）
  let page = await newPage(ctx, 'light');
  await goto(page, `${BASE}/inbox`);
  await settle(page);
  await page.screenshot({ path: OUT + 'hero-generate.png' });
  console.log('OK hero-generate.png');
  await page.close();

  // 2-3. 阅读页：笔记 / 对照（浅色）
  page = await newPage(ctx, 'light');
  await goto(page, `${BASE}/library/${DOC_ID}`);
  await settle(page);
  await page.screenshot({ path: OUT + 'reading-note.png' });
  console.log('OK reading-note.png');

  const cmp = page.getByText('对照', { exact: true }).first();
  if (await cmp.count()) {
    await cmp.click();
    await page.waitForTimeout(1500);
    await page.screenshot({ path: OUT + 'reading-compare.png' });
    console.log('OK reading-compare.png');
  } else {
    console.log('WARN: 对照 tab not found');
  }
  await page.close();

  // 4. 笔记库（浅色）
  page = await newPage(ctx, 'light');
  await goto(page, `${BASE}/library`);
  await settle(page);
  await page.screenshot({ path: OUT + 'library.png' });
  console.log('OK library.png');
  await page.close();

  // 5. 夜读模式：阅读页（暗色）
  page = await newPage(ctx, 'dark');
  await goto(page, `${BASE}/library/${DOC_ID}`);
  await settle(page);
  await page.screenshot({ path: OUT + 'reading-dark.png' });
  console.log('OK reading-dark.png');
  await page.close();

  // 6. 思维导图（浅色）
  page = await newPage(ctx, 'light');
  await goto(page, `${BASE}/library/${DOC_ID}`);
  await settle(page);
  const mm = page.getByText('导图', { exact: true }).first();
  if (await mm.count()) {
    await mm.click();
    await page.waitForTimeout(2500);
    await page.screenshot({ path: OUT + 'mindmap.png' });
    console.log('OK mindmap.png');
  } else {
    console.log('WARN: 导图 tab not found');
  }
  await page.close();

  await browser.close();
  console.log('DONE');
})();
