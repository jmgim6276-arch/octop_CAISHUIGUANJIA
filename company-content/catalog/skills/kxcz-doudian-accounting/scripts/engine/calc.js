/**
 * 核算引擎（平台无关）
 *
 * 输入：标准模型（model.js）+ 平台元信息（adapter.json）+ 业务配置（pnl.config.json）
 * 输出：一份纯数据的核算结果对象，交给 build.js 渲染成 Excel。
 *
 * 这里只做数学，不碰任何 Excel / 平台字段名。
 */
const { r2, num, pctNum, sum, monthInfo, ymOf, readJSON, tmp } = require('../lib');
const M = require('./model');
const { validateReport } = require('./validate-report');

function expenseAmount(f) {
  return /入账|收入|贷入|credit/i.test(f.direction || '') ? -Math.abs(f.amount) : Math.abs(f.amount);
}

/** 费用科目匹配：规则来自 adapter.json 或配置覆盖 */
function resolveFeeRules(cfg, adapter) {
  const rules = (cfg.feeRules && cfg.feeRules.length) ? cfg.feeRules : (adapter.feeRules || []);
  return rules.map((r) => ({
    match: r.match || '',
    label: r.label || r.match || '其他费用',
    include: r.include !== false,
    note: r.note || '',
  }));
}

/** 用正则把费用流水归类到科目 */
function classifyFees(fees, rules) {
  const groups = new Map();     // label -> { label, include, note, count, amount, rows }
  const unmatched = [];
  for (const f of fees) {
    const text = `${f.category} ${f.remark}`;
    const rule = rules.find((r) => r.match && new RegExp(r.match).test(text));
    if (!rule) { unmatched.push(f); continue; }
    const g = groups.get(rule.label) || { label: rule.label, include: rule.include, note: rule.note, count: 0, amount: 0, rows: [] };
    g.count++; g.amount = r2(g.amount + expenseAmount(f)); g.rows.push(f);
    groups.set(rule.label, g);
  }
  const arr = [...groups.values()];
  // 未匹配到的费用：按科目名聚合，默认计入（保守：宁可多计成本，不可漏计）
  const byName = new Map();
  for (const f of unmatched) {
    const k = f.category || '其他费用';
    const g = byName.get(k) || { label: k, include: true, note: '未在费用规则中显式定义，按原科目名计入（请核对口径）', count: 0, amount: 0, rows: [] };
    g.count++; g.amount = r2(g.amount + expenseAmount(f)); g.rows.push(f);
    byName.set(k, g);
  }
  for (const g of byName.values()) arr.push(g);
  return arr;
}

/** 主计算 */
function compute(cfg) {
  const adapter = require('../lib').loadAdapter(cfg.adapter);
  const mi = monthInfo(cfg.reportMonth);
  const rm = cfg.reportMonth;

  const model = M.loadModel(cfg);
  validateReport(model, cfg);
  const warnings = M.validate(model, cfg);

  // 期间过滤：利润表只计入本期（结算月份 / 动账月份）；无时间的行保留（避免漏数）
  const stl = model.settlements.filter((s) => !s.settleTime || ymOf(s.settleTime) === rm);
  const fees = model.fees.filter((x) => !x.time || ymOf(x.time) === rm);
  if (stl.length !== model.settlements.length) {
    console.log(`[filter] 结算明细：全量 ${model.settlements.length} 单 → 本期(${rm}) ${stl.length} 单`);
  }
  if (fees.length !== model.fees.length) {
    console.log(`[filter] 费用流水：全量 ${model.fees.length} 条 → 本期(${rm}) ${fees.length} 条`);
  }

  // ---- 派生汇总 ----
  const orderMonths = M.rollupOrdersByMonth(model.orders);
  const settledIds = new Set(stl.map(s => s.orderId));
  const products = M.rollupProducts(model.orders.filter(o => settledIds.has(o.orderId)), null);
  const rules = resolveFeeRules(cfg, adapter);
  const agg = M.rollupSettlements(stl, fees, rules);

  // ---- 结算口径（利润表主口径） ----
  // 结算退款：部分平台（如微信小店）在结算明细里逐单给出「结算前/后用户退款」，
  // 此时收入应按 实付 + 补贴 − 退款 计；平台的结算明细若本身已是净额（抖店），该值为 0，不受影响。
  const PAY = r2(sum(stl, 'payAmount'));
  const SUB = r2(sum(stl, 'subsidyAmount'));
  const REF = r2(sum(stl, 'refundAmount'));
  const GROSS = r2(PAY + SUB);
  const INC = r2(PAY + SUB - REF);
  if (REF > 0) console.log(`[caliber] 结算明细含退款 ${REF.toFixed(2)} 元，已从结算收入中冲减（收入 ${GROSS.toFixed(2)} → ${INC.toFixed(2)}）`);
  // 「平台费用」字段的语义因平台而异，由映射声明 feeIncludesRefund（经 std_meta.json 传到这里）：
  //   微信小店的 expenseAmount / expense_amount 是**支出总额**，已经包含结算前退款。
  //   若原样当费用计入，就会与上面收入侧的退款冲减重复扣一次 —— 同一笔退款被扣两遍。
  //   （实测某店 2026-09：支出总额 6728.85 里有 4716.42 是退款，净利被少算 4716.42。）
  const FEE_TOTAL = r2(sum(stl, 'platformFee'));
  const feeIncludesRefund = !!(model.meta && model.meta.feeIncludesRefund);
  let feeRefundPortion = 0;
  if (feeIncludesRefund && FEE_TOTAL > 0) {
    for (const s of stl) {
      const f = num(s.platformFee);
      const rf = num(s.refundAmount);
      if (f > 0 && rf > 0) feeRefundPortion += Math.min(f, rf);
    }
    feeRefundPortion = r2(Math.min(feeRefundPortion, FEE_TOTAL));
    if (feeRefundPortion > 0) {
      console.log(`[caliber] 平台费用字段含结算退款：已从费用中剔除 ${feeRefundPortion.toFixed(2)} 元`
        + `（${FEE_TOTAL.toFixed(2)} → ${r2(FEE_TOTAL - feeRefundPortion).toFixed(2)}），避免同一笔退款被扣两次`);
    }
  }
  const FEE = -r2(FEE_TOTAL - feeRefundPortion);      // 负数（费用）
  const COMM = -r2(sum(stl, 'commission'));           // 负数（费用）
  const NET = r2(INC + FEE + COMM);
  const settleCnt = stl.length;

  const commRate = PAY ? -COMM / PAY : 0;
  const channels = Object.keys(agg.byChannel || {});
  const singleChannel = channels.length === 1 && channels[0] !== '(自播/无达人)' ? channels[0] : '';
  const feeRateVals = [...new Set(stl.map((s) => s.platformFeeRate).filter((v) => v != null))];
  const feeRatePct = feeRateVals.length ? pctNum(feeRateVals[0]) : (PAY ? r2(Math.abs(-FEE) / PAY * 100) : adapter.defaultPlatformFeeRate || 0);
  const feeRate = feeRatePct / 100;

  // ---- 其他平台扣费（资金流水实绩） ----
  const feeGroups = classifyFees(fees, rules);
  const otherFees = feeGroups.filter((g) => g.include).map((g) => ({
    label: g.label, amount: -g.amount, count: g.count, note: g.note,
  }));
  const refRows = feeGroups.filter((g) => !g.include).map((g) => ({
    label: g.label, amount: g.amount, count: g.count, note: g.note || '资金调拨/非费用科目，仅作参考',
  }));
  // 物流类单笔成本（用于单件经济模型）
  const logistic = feeGroups.find((g) => g.include && /配送|运费|物流/.test(g.label));
  const logisticsPerUnit = logistic && logistic.count ? r2(logistic.amount / logistic.count) : 0;

  // ---- 广告消耗 ----
  const adsRaw = model.ads || {};
  const advSpend = adsRaw.totalSpend == null ? null : num(adsRaw.totalSpend);
  const ADV = advSpend ? -advSpend : 0;
  const advNote = adsRaw.note || (advSpend == null ? '未采集到广告数据，按 0 计（需人工确认）' : '');

  const otherTotal = r2(otherFees.reduce((s, f) => s + f.amount, 0));
  const PLAT = r2(NET + otherTotal + ADV);

  // 重复计入风险：费用流水里已经有推广/广告科目，广告账户又单独给了消耗
  const adFeeLabels = otherFees.filter((f) => /推广|广告|直通车|万相台|千川|京准通|多多搜索/.test(f.label));
  if (adFeeLabels.length && advSpend) {
    warnings.push(`推广费可能重复计入：费用账单里已有「${adFeeLabels.map((x) => x.label).join('、')}」${Math.abs(adFeeLabels.reduce((s, x) => s + x.amount, 0)).toFixed(2)} 元，广告账户口径又给出 ${advSpend.toFixed(2)} 元。请二选一，或在 feeRules 里把账单侧推广科目设为 include:false。`);
  }

  // ---- 订单口径 ----
  const om = orderMonths[rm] || { ym: rm, orders: 0, paidCnt: 0, paidAmt: 0, doneCnt: 0, doneAmt: 0, refundCnt: 0, refundAmt: 0 };
  const refRate = om.paidAmt ? om.refundAmt / om.paidAmt : 0;

  // ---- 商品成本（供应商结算） ----
  const MAP = cfg.productMap || [];
  const SUPPLIERS = cfg.suppliers || [];
  const matchProduct = (id, name) =>
    MAP.find((m) => m.pid && String(m.pid) === String(id)) ||
    MAP.find((m) => m.pname === name) ||
    MAP.find((m) => m.srcName === name) ||
    null;

  const costRows = Object.keys(products).map((k) => {
    const p = products[k];
    const m = matchProduct(k, p.name);
    const price = m ? num(m.price) : 0;
    const share = m ? (m.share == null ? 1 : num(m.share)) : 0;
    const caliber = m ? (m.caliber || '净完成件数') : '净完成件数';
    const baseQty = /支付/.test(caliber) ? p.payQty : p.doneQty;
    return {
      id: k, name: p.name,
      supName: m ? (m.supName || (SUPPLIERS.find((s) => s.code === m.supCode) || {}).name || '') : '',
      supCode: m ? (m.supCode || '') : '',
      price, share, caliber,
      mapped: !!m,
      payQty: p.payQty, payAmt: r2(p.payAmt),
      refQty: p.refQty, refAmt: r2(p.refAmt),
      doneQty: p.doneQty, doneAmt: r2(p.doneAmt),
      baseQty,
      payable: r2(baseQty * price * share),
    };
  }).sort((a, b) => b.payAmt - a.payAmt);

  const supAgg = SUPPLIERS.map((s) => {
    const rows = costRows.filter((r) => r.supCode ? r.supCode === s.code : r.supName === s.name);
    return {
      ...s,
      prodCnt: rows.length,
      qty: rows.reduce((a, x) => a + x.baseQty, 0),
      payable: r2(rows.reduce((a, x) => a + x.payable, 0)),
    };
  });
  const totalPayable = r2(supAgg.reduce((s, x) => s + x.payable, 0));
  const totalBaseQty = costRows.reduce((s, x) => s + x.baseQty, 0);
  const unmapped = costRows.filter((r) => !r.mapped);

  // ---- 经营利润 ----
  const NP = r2(PLAT - totalPayable);
  const NPM = PAY ? NP / PAY : 0;

  // ---- 风险指标 ----
  const maxSupShare = totalPayable ? Math.max(...supAgg.map((s) => s.payable), 0) / totalPayable : 0;
  const risks = [];
  risks.push({
    label: '渠道集中度',
    value: singleChannel ? `100%（${settleCnt} 单全部来自「${singleChannel}」）` : `${channels.length} 个渠道来源`,
    level: singleChannel ? 'high' : 'ok',
  });
  risks.push({
    label: '供应商集中度',
    value: supAgg.length ? `${supAgg.length} 家供应商，最大一家占应付货款 ${(maxSupShare * 100).toFixed(1)}%` : '未配置供应商',
    level: maxSupShare > 0.8 ? 'high' : 'ok',
  });
  risks.push({
    label: '退款率（订单口径）',
    value: `${(refRate * 100).toFixed(1)}%`,
    level: refRate > 0.3 ? 'high' : 'ok',
  });
  if (unmapped.length) risks.push({ label: '未映射商品', value: `${unmapped.length} 个（结算价按 0 计，成本被低估）`, level: 'high' });

  return {
    adapter, cfg, mi, rm,
    model, warnings,
    settlements: stl, fees,
    orderMonths, products, agg, feeGroups,
    settle: {
      cnt: settleCnt, pay: PAY, subsidy: SUB, gross: GROSS, refund: REF, income: INC,
      fee: FEE, commission: COMM, net: NET, feeTotal: FEE_TOTAL,
      feeIncludesRefund, feeRefundPortion,
      feeRatePct, feeRate, feeRateVals, commRate,
      channels, singleChannel,
    },
    otherFees, refRows, logisticsPerUnit,
    adLabelFinal: (adapter.adLabel || '推广费') + (adFeeLabels.length ? '（广告账户口径）' : ''),
    adv: { amount: ADV, spend: advSpend, note: advNote },
    platNet: PLAT,
    orderCaliber: { ...om, refRate },
    supplier: { costRows, supAgg, totalPayable, totalBaseQty, unmapped, mapCount: MAP.length },
    np: NP, npm: NPM,
    unitNp: settleCnt ? r2(NP / settleCnt) : 0,
    risks,
  };
}

module.exports = { compute, classifyFees, resolveFeeRules };
