/**
 * 抖店适配器 · 步骤 3：账单与结算抓取 → 标准模型
 *
 * 用法：node scripts/adapters/doudian/03_harvest_bills.js [--config ./pnl.config.json]
 *
 * 产出（落在 cfg.workDir）：
 *  - std_settlements.json    标准结算明细（逐单，元）—— 利润表收入的唯一事实来源
 *  - std_fees.json           标准费用/资金流水（逐条，元）
 *  - std_settle_months.json  「结算账单-月汇总」平台实绩（原始字段，供趋势备查）
 *  - raw_bills.json          原始接口返回（留痕用）
 *
 * 关键接口：POST /bill_center/domestic/shop/query_item
 *   坑：size 上限 100，传 200 会静默返回空数组（不是报错）。
 */
const { loadConfig, launchBrowser, readJSON, writeJSON, tmp, cents, r2, num, pctNum, sum, norm, monthRange } = require('../../lib');

const BILL_PAGE = 'https://fxg.jinritemai.com/ffa/fxg-bill/fund-detail-bill';
const API = 'https://fxg.jinritemai.com/bill_center/domestic/shop/query_item';
const SIZE = 100;
const MAX_PAGES = 10;

function appendMeta(cfg, patch) {
  const p = tmp(cfg, 'std_meta.json');
  const cur = readJSON(p, {}) || {};
  writeJSON(p, Object.assign(cur, patch));
}

(async () => {
  const cfg = loadConfig();
  const { browser, ctx } = await launchBrowser(cfg);
  const page = await ctx.newPage();
  await page.goto(BILL_PAGE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(9000);

  const call = async (body) => page.evaluate(async ({ url, b }) => {
    const resp = await fetch(url, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify(b),
    });
    return await resp.text();
  }, { url: API, b: body });

  const months = cfg.months.length ? cfg.months : [cfg.reportMonth];

  /* ---------- 1. 逐月：费用账单 + 结算明细 ---------- */
  const out = { charge: {}, settle: {} };
  for (const m of months) {
    const { start, end } = monthRange(m);
    for (const [bucket, qt, extra] of [
      ['charge', 'CHARGE_BILL_ITEM', {}],
      ['settle', 'SHOP_SETTLE_ORDERS', { order_id: '', pay_type: '' }],
    ]) {
      const rows = [];
      let total = null;
      for (let p = 0; p < MAX_PAGES; p++) {
        const body = Object.assign({ time_type: bucket === 'settle' ? 'SETTLE' : 'BILL_TIME', start_time: start, end_time: end, page: p, size: SIZE, query_type: qt }, extra);
        let j;
        try { j = JSON.parse(await call(body)); } catch (e) { console.log('[warn] parse', m, qt, p); break; }
        if (total === null) total = j.total;
        const d = j.data || [];
        rows.push(...d);
        if (d.length < SIZE) break;
        await page.waitForTimeout(400);
      }
      out[bucket][m] = { total, rows };
      console.log(`[${bucket}] ${m} total=${total} fetched=${rows.length}`);
    }
  }
  writeJSON(tmp(cfg, 'raw_bills.json'), out);

  const chg7 = norm((out.charge[cfg.reportMonth] || {}).rows);
  const stl7 = norm((out.settle[cfg.reportMonth] || {}).rows);
  if (!chg7.length && !stl7.length) {
    console.log('\n[警告] 出表月份账单为空：检查 (a) 该月是否真无交易；(b) 登录账号是否有财务权限（子账号常读不到，需主账号）');
  }

  /* ---------- 2. 翻译成标准结算明细 ---------- */
  const settlements = [];
  for (const m of months) {
    for (const r of norm((out.settle[m] || {}).rows)) {
      const pay = cents(r.settled_pay_amount);
      const comm = Math.abs(cents(r.commission));
      settlements.push({
        orderId: String(r.order_id || r.shop_order_id || ''),
        orderTime: r.order_time || '',
        settleTime: r.settle_time || '',
        productId: String(r.product_id || ''),
        productName: r.product_name || '',
        channel: r.author_name || '',
        payAmount: pay,
        subsidyAmount: cents(r.settled_subsidy_amount),
        platformFee: Math.abs(cents(r.platform_service_fee)),
        platformFeeRate: r.platform_service_fee_rate_percent == null ? '' : pctNum(r.platform_service_fee_rate_percent),
        commission: comm,
        commissionRate: pay ? r2(comm / pay * 100) : '',
        netEarning: cents(r.shop_net_earning),
        refundAmount: 0,
        mcn: r.partner_commission ? '有服务商分佣' : '',
      });
    }
  }
  writeJSON(tmp(cfg, 'std_settlements.json'), settlements);
  console.log(`\n[saved] std_settlements.json  共 ${settlements.length} 单（覆盖 ${months.length} 个月）`);

  /* ---------- 3. 翻译成标准费用流水 ---------- */
  const fees = [];
  for (const m of months) {
    for (const c of norm((out.charge[m] || {}).rows)) {
      const desc = c.remark || c.account_bill_desc || '';
      fees.push({
        time: c.bill_time || '',
        category: (desc.split('_')[0] || c.biz_type_desc || '其他').trim(),
        remark: desc,
        direction: c.fund_flow || '',
        amount: Math.abs(cents(c.account_amount)),
        orderId: String(c.shop_order_id || c.order_id || ''),
        account: c.account_type_name || '',
      });
    }
  }
  writeJSON(tmp(cfg, 'std_fees.json'), fees);
  console.log(`[saved] std_fees.json  共 ${fees.length} 条（覆盖 ${months.length} 个月）`);

  /* ---------- 4. 结算账单-月汇总（整年一次性返回） ---------- */
  try {
    const [ry] = cfg.reportMonth.split('-').map(Number);
    const start = cfg.settleSummaryStart || `${ry - 1}-10-01 00:00:00`;
    const end = cfg.settleSummaryEnd || `${cfg.reportMonth}-28 23:59:59`;
    const r = await call({ start_time: start, end_time: end, request_type: 2, page: 0, size: 20, query_type: 'SHOP_SETTLE_BILLS' });
    const j = JSON.parse(r);
    const list = norm(j.data).map((s) => (typeof s === 'string' ? JSON.parse(s) : s));
    writeJSON(tmp(cfg, 'std_settle_months.json'), list);
    console.log('\n[结算月汇总 SHOP_SETTLE_BILLS] 月份数 =', list.length);
    console.log('月份\t结算笔数\t用户实付\t补贴\t平台服务费\t达人佣金\t退款额\t净收益');
    for (const m of list) {
      console.log([m.bill_time, m.settled_order_cnt, cents(m.settled_order_pay_amount).toFixed(2), cents(m.total_subsidy_amount).toFixed(2),
        cents(m.total_platform_service_fee).toFixed(2), cents(m.total_commission).toFixed(2), cents(m.settled_refund_order_amount).toFixed(2), cents(m.total_net_earning).toFixed(2)].join('\t'));
    }

    /* ---------- 4b. 退款路径对账（关键） ----------
     * 抖店的退款走「负数行」：退款单在逐单结算明细里以 settled_pay_amount 为负的行出现，
     * 天然从结算收入中扣掉 —— 所以这些行的 refundAmount 才填 0（填了就会重复扣一次）。
     * 微信小店则相反：退款是独立字段，支出总额里又含一遍，需要 feeIncludesRefund 剔除。
     * 两条路容易混淆，这里用月汇总的 settled_refund_order_amount 反向校验：
     * 若两者不等，说明有退款没以负数行返回（跨月冲回、平台改版挪进费用账单），必须人工核。
     */
    const refundRows = settlements.filter((s) => s.payAmount < 0);
    const refundRowAmt = r2(refundRows.reduce((s, x) => s + x.payAmount, 0));
    const refundSumAmt = r2(list.reduce((s, m) => s + cents(m.settled_refund_order_amount), 0));
    const refundSumCnt = list.reduce((s, m) => s + (Number(m.settled_refund_order_cnt) || 0), 0);
    console.log(`\n[退款对账] 逐单明细中的退款行   ${refundRows.length} 行 / ${refundRowAmt.toFixed(2)} 元`);
    console.log(`           月汇总退款额合计     ${refundSumCnt} 单 / ${refundSumAmt.toFixed(2)} 元`);
    if (refundRows.length === refundSumCnt && Math.abs(refundRowAmt - refundSumAmt) < 0.02) {
      console.log('           ✓ 一致：退款已随负数行计入收入，refundAmount 保持 0（勿再单独冲减，否则重复扣）');
    } else {
      console.log('           ✗ 不一致：可能有退款未以负数行返回（跨月冲回 / 已挪入费用账单），出表前需人工核对');
    }
    const posNet = r2(settlements.filter((s) => s.payAmount > 0).reduce((s, x) => s + x.netEarning, 0));
    const settleFeeRow = r2(fees.filter((f) => f.category === '订单结算').reduce((s, f) => s + f.amount, 0));
    if (posNet > 0 && Math.abs(posNet - settleFeeRow) > 0.02) {
      console.log(`[提示] 结算明细正向行净收益合计 ${posNet.toFixed(2)} 与费用账单「订单结算」${settleFeeRow.toFixed(2)} 不等，`
        + '两者口径月份可能不同（账单按动账月、明细按结算月），差异可接受，金额越大越需留意。');
    }
  } catch (e) {
    console.log('[warn] 月汇总接口失败：', e.message.split('\n')[0]);
    writeJSON(tmp(cfg, 'std_settle_months.json'), []);
  }

  /* ---------- 5. 费用科目预览 ---------- */
  const byType = {};
  for (const f of fees) byType[f.category] = r2((byType[f.category] || 0) + f.amount);
  console.log('\n[费用科目汇总（全部月份）]');
  for (const k of Object.keys(byType).sort((a, b) => byType[b] - byType[a])) {
    console.log(`  ${k.padEnd(20)} ${byType[k].toFixed(2)}`);
  }
  console.log('[提示] 「配送费/运费险」即使虚拟类目也会收（约 2 元/单），务必核对，不要默认物流费为 0。');

  appendMeta(cfg, {
    adapter: 'doudian',
    platform: cfg.platformLabel || '抖音电商',
    method: '浏览器自动化采集（本机 Chrome + 登录态）',
    billPage: BILL_PAGE,
    sources: [
      `结算明细（逐单）：SHOP_SETTLE_ORDERS，全量 ${settlements.length} 单`,
      `费用账单（资金流水）：CHARGE_BILL_ITEM，全量 ${fees.length} 条`,
      `结算月汇总：SHOP_SETTLE_BILLS`,
      `采集时间：${new Date().toISOString()}`,
    ],
  });

  await browser.close();
  console.log('\n[done] doudian/03_harvest_bills');
})().catch((e) => { console.error('[fatal]', e.message); process.exit(1); });
