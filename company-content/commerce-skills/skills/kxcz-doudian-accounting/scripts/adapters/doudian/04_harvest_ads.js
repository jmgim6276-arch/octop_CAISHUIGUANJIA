/**
 * 抖店适配器 · 步骤 4：广告消耗（巨量千川）→ 标准广告模型
 *
 * 用法：node scripts/adapters/doudian/04_harvest_ads.js [--config ./pnl.config.json]
 *
 * 产出：cfg.workDir/std_ads.json
 *   { accounts: [{ aavid, name, balance, spend }], totalSpend, note }
 *
 * 要点：
 *  - 千川后台域名是 qianchuan.jinritemai.com，入口在抖店 fxg 的 /ffa/ad/promotion-v2。
 *  - 若账户余额为 0 且无投放计划，推广费即为 0（常见情况，不要按 GMV 比例拍脑袋估算）。
 *  - 抓不到不等于没有：务必在「数据口径说明」里写明来源与核验方式。
 */
const { loadConfig, launchBrowser, readJSON, writeJSON, tmp } = require('../../lib');

const AD_ENTRY = 'https://fxg.jinritemai.com/ffa/ad/promotion-v2';
// 「账户选择」页会把账户名列成「名称\nID: 1234567890123456」，这是最稳的账户 ID 来源
const AD_CHOOSE = 'https://fxg.jinritemai.com/ffa/ad/promotion-v2/account/choose';
const BAL_API = (aavid) => `https://qianchuan.jinritemai.com/ad/api/v1/account/home/total-balance?gfversion=1.0.0.465&aavid=${aavid}`;
const ACCOUNT_RE = /([^\n]{2,40})\n\s*ID[:：]\s*(\d{8,})/g;

function appendMeta(cfg, patch) {
  const p = tmp(cfg, 'std_meta.json');
  const cur = readJSON(p, {}) || {};
  writeJSON(p, Object.assign(cur, patch));
}

(async () => {
  const cfg = loadConfig();
  const { browser, ctx } = await launchBrowser(cfg);

  const captured = [];
  ctx.on('response', async (r) => {
    try {
      const req = r.request();
      if (!['xhr', 'fetch'].includes(req.resourceType())) return;
      const u = r.url();
      if (!/(qianchuan\.jinritemai\.com|fxg\.jinritemai\.com)/.test(u)) return;
      if (!/(ad\/api|total-balance|list-summary|account|stat|report|balance|wallet|get-adv|user\/info)/i.test(u)) return;
      if (/access\/check|manifest|settings|\.js|\.css/.test(u)) return;
      const ct = r.headers()['content-type'] || '';
      if (!/json/i.test(ct)) return;
      const body = await r.text();
      if (!body || body.length < 20) return;
      captured.push({ url: u, body: body.slice(0, 50000) });
    } catch (e) {}
  });

  const page = await ctx.newPage();
  console.log('[nav] 打开千川入口');
  await page.goto(AD_ENTRY, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(15000);

  const harvestAavids = () => {
    const out = new Set();
    for (const c of captured) {
      for (const m of c.url.matchAll(/[?&]aavid=(\d{6,})/g)) out.add(m[1]);
      for (const m of c.body.matchAll(/"(?:aavid|adv_id|advertiser_id|advid)"\s*:\s*"?(\d{6,})"?/g)) out.add(m[1]);
    }
    return [...out];
  };

  let aavids = harvestAavids();

  if (!aavids.length) {
    try {
      aavids = await page.evaluate(() => {
        const out = new Set();
        const html = document.documentElement.innerHTML;
        for (const m of html.matchAll(/[?&]aavid=(\d{6,})/g)) out.add(m[1]);
        for (const m of html.matchAll(/"(?:aavid|adv_id|advertiser_id|advid)"\s*:\s*"?(\d{6,})"?/g)) out.add(m[1]);
        return [...out];
      });
    } catch (e) {}
  }

  if (!aavids.length) {
    console.log('[nav] 未直接取到账户，尝试点击账户卡片');
    try {
      const clicked = await page.evaluate(() => {
        const els = [...document.querySelectorAll('div,li,a,button')]
          .filter((e) => /账户|店铺|广告/.test((e.innerText || '').trim()) && (e.innerText || '').trim().length < 30);
        if (els.length) { els[0].click(); return els[0].innerText.trim().slice(0, 30); }
        return '';
      });
      if (clicked) {
        console.log('[click]', clicked);
        await page.waitForTimeout(12000);
        aavids = harvestAavids();
      }
    } catch (e) {}
  }

  let named = [];
  if (!aavids.length) {
    try {
      console.log('[nav] 打开账户选择页解析账户 ID');
      await page.goto(AD_CHOOSE, { waitUntil: 'domcontentloaded', timeout: 60000 });
      await page.waitForTimeout(12000);
      const txt = await page.evaluate(() => (document.body ? document.body.innerText : ''));
      named = [...txt.matchAll(ACCOUNT_RE)].map((m) => ({ name: m[1].trim(), aavid: m[2] }));
      aavids = [...new Set(named.map((n) => n.aavid))];
    } catch (e) { console.log('[nav] 账户选择页失败：', e.message.split('\n')[0]); }
  }
  console.log('[aavid]', aavids.length ? aavids.join(', ') : '(none)');

  const accounts = [];
  for (const aavid of aavids) {
    let bal = null;
    try {
      const t = await page.evaluate(async (url) => {
        const resp = await fetch(url, { credentials: 'include' });
        return await resp.text();
      }, BAL_API(aavid));
      const j = JSON.parse(t);
      const d = j.data || j;
      const raw = d.total_balance != null ? d.total_balance
        : d.totalBalance != null ? Number(d.totalBalance)
          : d.balance != null ? d.balance : null;
      bal = raw == null ? null : raw / 100;
      console.log(`[balance] aavid=${aavid}`, JSON.stringify(d).slice(0, 160));
    } catch (e) {
      console.log(`[balance] aavid=${aavid} 查询失败：${e.message.split('\n')[0]}`);
    }
    accounts.push({ aavid, name: (named.find((n) => n.aavid === aavid) || {}).name || '', balance: bal });
  }

  let spend = null;
  const hints = [];
  for (const c of captured) {
    try {
      const j = JSON.parse(c.body);
      const flat = JSON.stringify(j);
      for (const key of ['stat_cost', 'total_cost', 'cost', 'consume', 'spend']) {
        const m = flat.match(new RegExp(`"${key}"\\s*:\\s*"?([\\d.]+)"?`));
        if (m) hints.push({ key, value: Number(m[1]), url: c.url.split('?')[0] });
      }
    } catch (e) {}
  }
  if (hints.length) {
    const costs = hints.filter((h) => /stat_cost|total_cost|consume|spend/.test(h.key)).map((h) => h.value);
    if (costs.length) spend = Math.max(...costs);
  }

  const allZero = accounts.length > 0 && accounts.every((a) => !a.balance);
  const result = {
    accounts,
    spend,
    totalSpend: spend == null ? (allZero ? 0 : null) : spend,
    note: accounts.length === 0
      ? '未发现千川广告账户或无权限访问；推广费按 0 计需人工确认'
      : allZero
        ? `所有千川账户余额为 0，判定本期无投放消耗（推广费 = 0）`
        : '检测到账户余额/消耗，请人工核对归属期间',
    capturedHints: hints.slice(0, 20),
  };
  writeJSON(tmp(cfg, 'std_ads.json'), result);

  appendMeta(cfg, {
    adEntry: AD_ENTRY,
    adSummary: `千川账户 ${accounts.length} 个，消耗 ${result.totalSpend}：${result.note}`,
  });

  console.log('\n[std_ads.json]');
  console.log('账户数 =', accounts.length, '| 消耗 =', result.totalSpend, '|', result.note);

  await browser.close();
  console.log('[done] doudian/04_harvest_ads');
})().catch((e) => { console.error('[fatal]', e.message); process.exit(1); });
