/**
 * 抖店适配器 · 步骤 1：登录商家后台，保存登录态
 *
 * 用法：node scripts/adapters/doudian/01_login.js [--config ./pnl.config.json]
 *
 * 说明：
 *  - 必须有头模式，账号与验证码只能由用户本人输入；脚本只负责弹窗、检测、保存。
 *  - 支持「抖音 App 扫码」或子账号「手机号 + 短信验证码」。
 *  - 财务页面（费用账单 / 结算明细）通常需要主账号权限，子账号可能读不到，优先用主账号。
 *  - 默认最长等待 7 分钟；成功后写入 cfg.statePath。
 */
const { loadConfig, launchBrowser, saveState } = require('../../lib');

const MAX_WAIT_MS = Number(process.env.LOGIN_WAIT_MS || process.env.DOUDIAN_LOGIN_WAIT_MS || 7 * 60 * 1000);
const LANDING = 'https://fxg.jinritemai.com/';
const LOGIN_FALLBACK = 'https://fxg.jinritemai.com/login/common';

(async () => {
  const cfg = loadConfig();
  const { browser, ctx } = await launchBrowser(cfg, { headless: false, maximized: true, viewport: null, useState: false });
  const pages = [];
  ctx.on('page', (p) => pages.push(p));
  const page = await ctx.newPage();
  pages.push(page);

  console.log('[nav] 打开抖店首页');
  await page.goto(LANDING, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(4000);

  // 从首页找登录入口（页面结构多变，做多路兜底）
  let loginHref = '';
  try {
    loginHref = await page.evaluate(() => {
      const cands = [...document.querySelectorAll('a,[role="link"],button,div,span')]
        .filter((e) => /登录抖店|登录/.test((e.innerText || '').trim()) && (e.innerText || '').trim().length < 10);
      return cands.map((e) => (e.tagName === 'A' ? e.href : e.closest('a') ? e.closest('a').href : ''))
        .find((h) => h && /login/i.test(h)) || '';
    });
  } catch (e) {}

  const targets = [...new Set([loginHref, LOGIN_FALLBACK].filter(Boolean))];
  let reached = false;
  for (const u of targets) {
    try {
      console.log('[nav]', u);
      await page.goto(u, { waitUntil: 'domcontentloaded', timeout: 45000 });
      await page.waitForTimeout(5000);
      const txt = await page.evaluate(() => (document.body ? document.body.innerText.slice(0, 300) : ''));
      if (/扫码|验证码|账号登录|手机号/.test(txt)) { reached = true; break; }
    } catch (e) { console.log('[nav] err', e.message.split('\n')[0]); }
  }
  if (!reached) {
    try {
      await page.goto(LANDING, { waitUntil: 'domcontentloaded', timeout: 45000 });
      await page.waitForTimeout(3000);
      await page.evaluate(() => {
        const el = [...document.querySelectorAll('a,button,div,span')].find((e) => (e.innerText || '').trim() === '登录抖店');
        if (el) el.click();
      });
      await page.waitForTimeout(5000);
    } catch (e) {}
  }

  await page.bringToFront().catch(() => {});
  console.log('[ready] 登录页已就绪：', page.url());
  console.log('>>> 请在弹出的 Chrome 窗口中完成登录（扫码，或子账号手机号+短信验证码）<<<');
  console.log(`>>> 最长等待 ${Math.round(MAX_WAIT_MS / 60000)} 分钟 <<<`);

  const deadline = Date.now() + MAX_WAIT_MS;
  let ok = false;
  while (Date.now() < deadline) {
    await page.waitForTimeout(8000);
    let hasSession = false;
    try {
      const cookies = await ctx.cookies();
      hasSession = cookies.some((c) => /session/i.test(c.name) && /(jinritemai|douyin|bytedance)/.test(c.domain));
    } catch (e) {}
    const urls = [];
    for (const p of pages) { try { if (!p.isClosed()) urls.push(p.url()); } catch (e) {} }
    const cur = urls.find((u) => u.includes('fxg.jinritemai.com')) || urls[0] || '';
    console.log(`[poll] ${new Date().toISOString().slice(11, 19)} session=${hasSession} url=${cur.slice(0, 90)}`);
    if (hasSession && !cur.includes('about:blank') && !/login/i.test(cur)) { ok = true; break; }
  }

  if (!ok) {
    console.log('[fail] LOGIN_TIMEOUT —— 未检测到登录成功');
    await browser.close();
    process.exit(2);
  }
  await page.waitForTimeout(4000);
  await saveState(ctx, cfg);
  console.log('[ok] 登录成功，登录态已保存');
  await browser.close();
  process.exit(0);
})().catch((e) => { console.error('[fatal]', e.message); process.exit(1); });
