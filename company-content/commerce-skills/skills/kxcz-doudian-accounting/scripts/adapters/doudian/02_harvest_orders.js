/**
 * 抖店适配器 · 步骤 2：全量订单抓取 → 标准订单模型
 *
 * 用法：node scripts/adapters/doudian/02_harvest_orders.js [--config ./pnl.config.json]
 *
 * 产出（落在 cfg.workDir）：
 *  - std_orders.json   标准订单（一行 = 一个「订单 × 商品」，金额单位：元）
 *  - std_meta.json     采集元信息
 *
 * 要点：
 *  - 订单列表接口需要 __token，从订单页的任意请求 URL 里被动捕获，无法写死。
 *  - 退款判定用 order_status_info.order_status_text === '已完成'；数字型 order_status 各店含义不稳定。
 *  - 金额单位是「分」，必须 /100。
 */
const path = require('path');
const { loadConfig, launchBrowser, readJSON, writeJSON, tmp, cents, r2, monthInfo } = require('../../lib');
const M = require('../../engine/model');

const ORDER_PAGE = 'https://fxg.jinritemai.com/ffa/morder/order/list';
const PAGE_SIZE = 100;
const MAX_PAGES = 60;

function appendMeta(cfg, patch) {
  const p = tmp(cfg, 'std_meta.json');
  const cur = readJSON(p, {}) || {};
  writeJSON(p, Object.assign(cur, patch));
}

(async () => {
  const cfg = loadConfig();
  const { browser, ctx } = await launchBrowser(cfg);
  const page = await ctx.newPage();

  let TOKEN = '';
  ctx.on('request', (req) => {
    if (TOKEN) return;
    const m = req.url().match(/__token=([A-Za-z0-9]+)/);
    if (m) TOKEN = m[1];
  });

  console.log('[nav] 打开订单页以获取 __token');
  await page.goto(ORDER_PAGE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(10000);
  if (!TOKEN) {
    await page.waitForTimeout(6000);
    TOKEN = await page.evaluate(() => {
      const m = document.documentElement.innerHTML.match(/__token=([A-Za-z0-9]{8,})/);
      return m ? m[1] : '';
    }).catch(() => '');
  }
  if (!TOKEN) { console.error('[fail] 未捕获到 __token，请确认登录态有效（先跑 01_login.js）'); await browser.close(); process.exit(1); }
  console.log('[token]', TOKEN);

  const raw = [];
  for (let p = 0; p < MAX_PAGES; p++) {
    const body = await page.evaluate(async ({ p, token, size }) => {
      const resp = await fetch(
        `https://fxg.jinritemai.com/api/order/searchlist?page=${p}&pageSize=${size}&order_by=create_time&order=desc&tab=all&appid=1&__token=${token}`,
        { credentials: 'include' }
      );
      return await resp.text();
    }, { p, token: TOKEN, size: PAGE_SIZE });
    let list = [];
    try { list = JSON.parse(body).data || []; } catch (e) { console.log('[warn] page', p, '解析失败'); break; }
    console.log('[page]', p, 'got', list.length);
    raw.push(...list);
    if (list.length < PAGE_SIZE) break;
    await page.waitForTimeout(700);
  }
  writeJSON(tmp(cfg, 'raw_orders.json'), raw);
  console.log('[saved] raw_orders.json  原始订单数 =', raw.length);

  // ---------- 展开为「订单 × 商品」标准行 ----------
  const statusText = (o) => { try { return o.order_status_info.order_status_text || ''; } catch (e) { return ''; } };
  const std = [];
  for (const o of raw) {
    const status = statusText(o);
    const done = status === '已完成';
    const base = {
      orderId: String(o.shop_order_id || ''),
      createTime: o.create_time,
      payTime: o.pay_time > 0 ? o.pay_time : '',
      status,
      statusDone: done,
      platform: 'doudian',
    };
    const items = Array.isArray(o.product_item) && o.product_item.length ? o.product_item : [null];
    for (const it of items) {
      std.push(M.normalizeOrder(Object.assign({}, base, {
        payAmount: it ? cents(it.pay_amount) : cents(o.pay_amount),
        refundAmount: 0,
        productId: it ? (it.product_id || '') : '',
        productName: it ? (it.product_name || '(未拆分商品)') : '(未拆分商品)',
        skuName: it ? (it.spec_desc || it.sku_name || '') : '',
        qty: it ? (it.quantity || 1) : 1,
        channel: '',
      })));
    }
  }
  writeJSON(tmp(cfg, 'std_orders.json'), std);
  console.log('[saved] std_orders.json  标准行数 =', std.length);

  appendMeta(cfg, {
    adapter: 'doudian',
    platform: cfg.platformLabel || '抖音电商',
    method: '浏览器自动化采集（本机 Chrome + 登录态）',
    orderPage: ORDER_PAGE,
    sources: [
      `订单数据：/api/order/searchlist（原始 ${raw.length} 单 → 标准 ${std.length} 行）`,
      `采集时间：${new Date().toISOString()}`,
    ],
  });

  // ---------- 订单口径月度预览 ----------
  const byMonth = M.rollupOrdersByMonth(std);
  const months = Object.keys(byMonth).sort();
  console.log('\n[订单口径·按自然月]  单位：元');
  console.log('月份\t订单数\t支付单\t支付额\t完成单\t完成额\t退款单\t退款额');
  for (const m of months) {
    const a = byMonth[m];
    console.log([m, a.orders, a.paidCnt, a.paidAmt, a.doneCnt, a.doneAmt, a.refundCnt, a.refundAmt].join('\t'));
  }

  const rm = cfg.reportMonth;
  const products = M.rollupProducts(std, rm);
  console.log(`\n[商品维度 · ${rm || '未指定出表月份'}]  单位：元`);
  console.log('商品\t支付件\t支付额\t完成件\t完成额\t退款件\t退款额');
  for (const k of Object.keys(products)) {
    const p = products[k];
    console.log([p.name, p.payQty, p.payAmt, p.doneQty, p.doneAmt, p.refQty, p.refAmt].join('\t'));
  }
  if (rm && !Object.keys(products).length) {
    console.log('[提示] 该月无已支付订单。请从上表中挑一个交易最集中的完整月份作为 reportMonth。');
  }

  await browser.close();
  console.log('\n[done] doudian/02_harvest_orders');
})().catch((e) => { console.error('[fatal]', e.message); process.exit(1); });
