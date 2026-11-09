/**
 * 标准数据模型（平台无关的核算输入契约）
 *
 * 所有适配器（浏览器型 / 文件导入型）都必须产出这 5 个文件到 cfg.workDir：
 *   std_orders.json          订单流水（逐单）      —— 订单口径、供应商结算量、退款率
 *   std_settlements.json     结算/货款明细（逐单）  —— 利润表收入与平台费用的唯一事实来源
 *   std_fees.json            费用/资金流水（逐条）  —— 其他平台扣费（配送费、运费险、保证金…）
 *   std_settle_months.json   结算月度汇总（平台实绩，可选）
 *   std_ads.json             广告消耗（可选）
 *   std_meta.json            采集元信息（平台、来源、账号、采集时间）
 *
 * 约定（非常重要）：
 *   - 金额单位一律为【元】，适配器负责把「分」「厘」等换算过来。
 *   - 费用类字段存【正数】，符号在计算层统一处理，避免适配器各自约定符号导致算错。
 *   - 时间统一为 'YYYY-MM-DD HH:mm:ss' 文本。
 *   - 缺失字段一律给 '' 或 0，不要给 undefined，否则 Excel 会显示空白且公式断裂。
 */
const { r2, num, sum, dt, ymOf, monthInfo, readJSON, writeJSON, tmp } = require('../lib');

/* ---------------- 字段定义 ---------------- */
const ORDER_FIELDS = {
  orderId: '订单号',
  createTime: '下单时间',
  payTime: '支付时间',
  status: '订单状态文本（如 已完成 / 已关闭 / 交易成功）',
  statusDone: '是否净成交（true/false）',
  payAmount: '买家实付金额（元）',
  refundAmount: '退款金额（元）',
  productId: '商品ID',
  productName: '商品名称',
  skuName: '规格',
  qty: '件数',
  channel: '渠道/达人',
  platform: '平台',
};

const SETTLE_FIELDS = {
  orderId: '订单号',
  orderTime: '下单时间',
  settleTime: '结算时间',
  productId: '商品ID',
  productName: '商品名称',
  channel: '渠道/达人（自播留空）',
  payAmount: '用户实付（元）',
  subsidyAmount: '平台补贴（元）',
  platformFee: '平台服务费（元，正数）',
  platformFeeRate: '平台服务费率（%，数值）',
  commission: '达人/达人佣金（元，正数）',
  commissionRate: '佣金率（%，数值，可空）',
  netEarning: '货款净收益（元）',
  refundAmount: '结算退款（元，正数）',
  mcn: '服务机构/团长',
};

const FEE_FIELDS = {
  time: '动账时间',
  category: '费用科目/类型',
  remark: '说明',
  direction: '方向（出账 / 入账）',
  amount: '金额（元，填正数）',
  orderId: '关联单号',
  account: '账户',
};

const MODEL_FILES = {
  orders: 'std_orders.json',
  settlements: 'std_settlements.json',
  fees: 'std_fees.json',
  settleMonths: 'std_settle_months.json',
  ads: 'std_ads.json',
  meta: 'std_meta.json',
};

/* ---------------- 归一化 ---------------- */

/** 状态文本 → 是否净成交。平台状态词不同，这里给出通用判定；适配器可显式给 statusDone 覆盖 */
const DONE_WORDS = ['已完成', '交易成功', '已收货', '交易完成', '已结算', '订单完成', '已确认收货'];
const REFUND_WORDS = ['已关闭', '交易关闭', '退款成功', '已退款', '交易取消', '已取消', '退货成功', '部分退款'];
function isDone(status, explicit) {
  if (explicit === true || explicit === 'true') return true;
  if (explicit === false || explicit === 'false') return false;
  const s = String(status || '');
  if (!s) return false;
  if (DONE_WORDS.some((w) => s.includes(w))) return true;
  if (REFUND_WORDS.some((w) => s.includes(w))) return false;
  return false; // 未识别一律按「未完成」处理（保守：宁可少算成本，不可多算）
}

function normalizeOrder(o) {
  return {
    orderId: String(o.orderId == null ? '' : o.orderId),
    createTime: dt(o.createTime),
    payTime: o.payTime ? dt(o.payTime) : '',
    status: String(o.status == null ? '' : o.status),
    statusDone: isDone(o.status, o.statusDone),
    payAmount: num(o.payAmount),
    refundAmount: num(o.refundAmount),
    refundQty: o.refundQty == null || o.refundQty === '' ? null : num(o.refundQty),
    productId: String(o.productId == null ? '' : o.productId),
    productName: String(o.productName == null ? '' : o.productName),
    skuName: String(o.skuName == null ? '' : o.skuName),
    qty: num(o.qty) || 1,
    channel: String(o.channel == null ? '' : o.channel),
    platform: String(o.platform == null ? '' : o.platform),
  };
}

function normalizeSettlement(s) {
  const pay = num(s.payAmount);
  return {
    orderId: String(s.orderId == null ? '' : s.orderId),
    orderTime: s.orderTime ? dt(s.orderTime) : '',
    settleTime: s.settleTime ? dt(s.settleTime) : '',
    productId: String(s.productId == null ? '' : s.productId),
    productName: String(s.productName == null ? '' : s.productName),
    channel: String(s.channel == null ? '' : s.channel),
    payAmount: pay,
    subsidyAmount: num(s.subsidyAmount),
    platformFee: Math.abs(num(s.platformFee)),
    platformFeeRate: s.platformFeeRate == null || s.platformFeeRate === '' ? null : num(s.platformFeeRate),
    commission: Math.abs(num(s.commission)),
    commissionRate: s.commissionRate == null || s.commissionRate === '' ? null : num(s.commissionRate),
    netEarning: s.netEarning == null || s.netEarning === ''
      ? r2(pay + num(s.subsidyAmount) - Math.abs(num(s.platformFee)) - Math.abs(num(s.commission)) - Math.abs(num(s.refundAmount)))
      : num(s.netEarning),
    refundAmount: Math.abs(num(s.refundAmount)),
    mcn: String(s.mcn == null ? '' : s.mcn),
  };
}

function normalizeFee(f) {
  return {
    time: f.time ? dt(f.time) : '',
    category: String((f.category == null ? '' : f.category)).trim(),
    remark: String(f.remark == null ? '' : f.remark),
    direction: String(f.direction == null ? '' : f.direction),
    amount: num(f.amount),
    orderId: String(f.orderId == null ? '' : f.orderId),
    account: String(f.account == null ? '' : f.account),
  };
}

/* ---------------- 读入标准模型 ---------------- */
function loadModel(cfg) {
  const rd = (k, fb) => readJSON(tmp(cfg, MODEL_FILES[k]), fb);
  const orders = (rd('orders', []) || []).map(normalizeOrder);
  const settlements = (rd('settlements', []) || []).map(normalizeSettlement);
  const fees = (rd('fees', []) || []).map(normalizeFee);
  return {
    orders,
    settlements,
    fees,
    settleMonths: rd('settleMonths', []) || [],
    ads: rd('ads', { totalSpend: null, note: '' }) || { totalSpend: null, note: '' },
    meta: rd('meta', {}) || {},
  };
}

/* ---------------- 汇总层（从标准模型派生，不依赖平台） ---------------- */

/**
 * 订单口径月度统计：按下单月份归属
 * 注意：标准订单是「订单 × 商品」粒度（一单多品会有多行），
 *       因此笔数按 orderId 去重，金额按行累加（行金额之和 = 订单总额）。
 */
function rollupOrdersByMonth(orders) {
  const byMonth = {};
  const orderSeen = {};   // ym -> Set(orderId)
  const paidSeen = {};    // ym -> Set(orderId)
  const doneSeen = {}, refundSeen = {};
  for (const o of orders) {
    if (!o.createTime) continue;
    const k = ymOf(o.createTime);
    if (!k) continue;
    if (!byMonth[k]) {
      byMonth[k] = { ym: k, orders: 0, paidCnt: 0, paidAmt: 0, doneCnt: 0, doneAmt: 0, refundCnt: 0, refundAmt: 0 };
      orderSeen[k] = new Set(); paidSeen[k] = new Set();
      doneSeen[k] = new Set(); refundSeen[k] = new Set();
    }
    const a = byMonth[k];
    const id = o.orderId || `__row${orderSeen[k].size}`;
    if (!orderSeen[k].has(id)) { orderSeen[k].add(id); a.orders++; }
    if (!o.payTime) continue;             // 未支付不计入成交
    a.paidAmt = r2(a.paidAmt + o.payAmount);
    if (!paidSeen[k].has(id)) {
      paidSeen[k].add(id);
      a.paidCnt++;
    }
    if (o.statusDone && !doneSeen[k].has(id)) { doneSeen[k].add(id); a.doneCnt++; }
    if (o.refundAmount > 0 && !refundSeen[k].has(id)) { refundSeen[k].add(id); a.refundCnt++; }
    if (o.statusDone) a.doneAmt = r2(a.doneAmt + o.payAmount - o.refundAmount);
    a.refundAmt = r2(a.refundAmt + o.refundAmount);
  }
  return byMonth;
}

/** 商品维度（指定月份）：支付/完成/退款 件数与金额 */
function rollupProducts(orders, ym) {
  const products = {};
  for (const o of orders) {
    if ((ym && ymOf(o.createTime) !== ym) || !o.payTime) continue;
    const key = o.productId || o.productName;
    if (!key) continue;
    if (!products[key]) products[key] = { id: key, name: o.productName, payQty: 0, payAmt: 0, doneQty: 0, doneAmt: 0, refQty: 0, refAmt: 0 };
    const p = products[key];
    const qty = o.qty || 1;
    p.payQty += qty; p.payAmt = r2(p.payAmt + o.payAmount);
    const refunded = o.refundQty == null ? (o.payAmount > 0 && o.refundAmount >= o.payAmount ? qty : 0) : o.refundQty;
    p.refQty += refunded; p.refAmt = r2(p.refAmt + o.refundAmount);
    if (o.statusDone) { p.doneQty += qty - refunded; p.doneAmt = r2(p.doneAmt + o.payAmount - o.refundAmount); }
  }
  return products;
}

/** 结算维度归集：按渠道、按商品、按费用科目 */
function rollupSettlements(settlements, fees, feeRules) {
  const byChannel = {}, byProduct = {}, charge = {};
  for (const s of settlements) {
    const key = s.channel || '(自播/无达人)';
    const a = (byChannel[key] ||= { n: 0, pay: 0, fee: 0, comm: 0, net: 0 });
    a.n++; a.pay = r2(a.pay + s.payAmount); a.fee = r2(a.fee + s.platformFee);
    a.comm = r2(a.comm + s.commission); a.net = r2(a.net + s.netEarning);
    const p = (byProduct[s.productName] ||= { n: 0, pay: 0, fee: 0, comm: 0, net: 0 });
    p.n++; p.pay = r2(p.pay + s.payAmount); p.fee = r2(p.fee + s.platformFee);
    p.comm = r2(p.comm + s.commission); p.net = r2(p.net + s.netEarning);
  }
  for (const f of fees) {
    const t = f.category || '其他';
    const g = (charge[t] ||= { n: 0, amt: 0, flow: {} });
    g.n++; g.amt = r2(g.amt + f.amount);
    const fl = f.direction || '?';
    g.flow[fl] = r2((g.flow[fl] || 0) + f.amount);
  }
  return { byChannel, byProduct, charge };
}

/** 简易校验：返回告警清单（不阻断流程，但要写进口径说明） */
function validate(model, cfg) {
  const w = [];
  if (!model.orders.length) w.push('未读到订单数据（std_orders.json 为空）：订单口径分析与供应商结算量会全部为 0。');
  if (!model.settlements.length) w.push('未读到结算明细（std_settlements.json 为空）：利润表收入会全部为 0，请确认适配器是否成功执行、账号是否有财务权限。');
  if (!model.fees.length) w.push('未读到费用/资金流水（std_fees.json 为空）：配送费、运费险、保证金等其他扣费可能被漏计，请确认该平台是否存在此类费用。');
  const noTime = model.settlements.filter((s) => !s.settleTime).length;
  if (noTime) w.push(`结算明细中有 ${noTime} 条缺少结算时间（settleTime），可能影响期间归属判断。`);
  const noStatus = model.orders.filter((o) => o.payTime && !o.status).length;
  if (noStatus) w.push(`订单中有 ${noStatus} 条已支付但状态文本为空，退款判定可能不准，请在适配器里补充状态映射。`);
  if (!cfg.reportMonth) w.push('未配置 reportMonth（出表月份）。');
  return w;
}

module.exports = {
  ORDER_FIELDS, SETTLE_FIELDS, FEE_FIELDS, MODEL_FILES,
  normalizeOrder, normalizeSettlement, normalizeFee, isDone,
  loadModel, rollupOrdersByMonth, rollupProducts, rollupSettlements, validate,
};
