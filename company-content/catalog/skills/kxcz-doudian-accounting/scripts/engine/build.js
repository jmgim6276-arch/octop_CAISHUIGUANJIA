/**
 * Excel 渲染层（平台无关）
 *
 * 把 calc.compute() 的结果对象渲染成两个工作簿：
 *   主文件（6 张）：内部利润表 / 商品级结算表 / 供应商结算汇总 / 结算明细 / 费用账单明细 / 数据口径说明
 *   备查文件（7 张）：商品-供应商映射 / 供应商档案 / 供应商价格表 / 单件经济模型 / 订单口径经营分析 / 费用科目汇总 / 结算月度汇总
 *
 * 技术约定：
 *  - 所有公式同时写入缓存结果 { formula, result }，不打开 Excel 也能预览到数值。
 *  - 配色：黄格 = 手工填写，绿格 = 自动计算，浅红 = 异常。
 *  - 使用 getRow(r).getCell(数字) 形式，避免 exceljs 的 "A Cell needs a Row" 报错。
 */
const path = require('path');
const { resolveModule, r2, num } = require('../lib');

const EJS = resolveModule('exceljs');

/* ---------------- 样式 ---------------- */
const money = '#,##0.00;[Red]-#,##0.00';
const pct = '0.00%';
const titleStyle = { font: { bold: true, size: 14, color: { argb: 'FF1F2937' } } };
const titleFill = { type: 'pattern', pattern: 'solid', fgColor: { argb: 'FFEEF2FF' } };
const headerFill = { type: 'pattern', pattern: 'solid', fgColor: { argb: 'FFEEF2FF' } };
const headerFont = { bold: true, color: { argb: 'FF1E3A8A' } };
const inputFill = { type: 'pattern', pattern: 'solid', fgColor: { argb: 'FFFFF7CC' } };
const calcFill = { type: 'pattern', pattern: 'solid', fgColor: { argb: 'FFF0FDF4' } };
const warnFill = { type: 'pattern', pattern: 'solid', fgColor: { argb: 'FFFEF2F2' } };
const thin = { style: 'thin', color: { argb: 'FFD1D5DB' } };
const border = { top: thin, left: thin, bottom: thin, right: thin };
const f = (formula, result) => ({ formula, result });

/** 文件名净化：平台名可能含 / \ : * ? " < > | 等非法字符（如「淘宝/天猫」） */
const safeName = (s) => String(s == null ? '' : s).replace(/[\\/:*?"<>|]/g, '-').replace(/\s+/g, ' ').trim();

function mkHelper(wb) {
  const mkSheet = (name, title, subtitle, cols) => {
    const ws = wb.addWorksheet(name, { views: [{ showGridLines: false }] });
    if (cols) ws.columns = cols;
    ws.getCell('A1').value = title; ws.getCell('A1').style = titleStyle; ws.getCell('A1').fill = titleFill;
    if (subtitle) { ws.getCell('A2').value = subtitle; ws.getCell('A2').font = { size: 9, color: { argb: 'FF6B7280' } }; }
    return ws;
  };
  const headRow = (ws, r, heads) => {
    const row = ws.getRow(r);
    heads.forEach((h, i) => {
      const c = row.getCell(i + 1);
      c.value = h; c.fill = headerFill; c.font = headerFont; c.border = border;
      c.alignment = { horizontal: 'center', wrapText: true };
    });
    return row;
  };
  return { mkSheet, headRow };
}

/**
 * 渲染
 * @param {object} R  calc.compute() 的结果
 * @returns {{mainPath:string, backupPath:string}}
 */
async function render(R) {
  const { cfg, mi, rm, adapter, model, settle, orderCaliber, supplier, products, agg } = R;
  const plat = cfg.platformLabel || adapter.label || cfg.adapter;
  const C = (v) => r2(v);   // 标准模型已是元，直接取两位

  const SUP_BLANK = 9;
  const SUP_ROWS = supplier.supAgg.length + SUP_BLANK;
  const E_TOT = 4 + SUP_ROWS;
  const DET = `商品级结算表-${mi.short}`;
  const SUM_SHEET = `供应商结算汇总-${mi.short}`;

  const mainFileName = safeName(cfg.mainFileName) || `${safeName(plat)}-内部利润表-${mi.cn}.xlsx`;
  const backupFileName = safeName(cfg.backupFileName) || `附件-明细备查-${mi.cn}.xlsx`;

  /* ================================================================ *
   * 主文件
   * ================================================================ */
  const wb = new EJS.Workbook();
  wb.creator = '凯旋创智 · 抖店核算 · ' + plat;
  const { mkSheet, headRow } = mkHelper(wb);

  // ---- 1. 内部利润表（先建，确保是第一个标签） ----
  const ws1 = wb.addWorksheet(`内部利润表-${mi.cn}`, { views: [{ showGridLines: false }] });
  ws1.columns = [{ width: 4 }, { width: 44 }, { width: 16 }, { width: 12 }, { width: 56 }];

  // ---- 2. 商品级结算表 ----
  const wsD = mkSheet(DET, `${mi.cn} 商品级结算表（结算明细层 · 黄格手工填写）`,
    '「供应商」「结算价(元/件)」「分成比例」「计价口径」为手工填写格；应付货款 = 应结算件数 × 结算价 × 分成比例，自动计算；新增供应商直接加行',
    [{ width: 34 }, { width: 16 }, { width: 10 }, { width: 13 }, { width: 10 }, { width: 13 }, { width: 11 }, { width: 13 }, { width: 10 }, { width: 12 }, { width: 13 }, { width: 12 }]);
  headRow(wsD, 3, ['商品名称', '供应商', '支付件数', '支付金额', '退款件数', '退款金额', '净完成件数', '应结算件数', '结算价(元/件)', '分成比例', '应付货款', '对账状态']);
  let rd = 4;
  for (const x of supplier.costRows) {
    const rr = wsD.getRow(rd);
    rr.getCell(1).value = x.name;
    rr.getCell(2).value = x.supName || (x.mapped ? '' : '未映射');
    rr.getCell(3).value = x.payQty; rr.getCell(4).value = x.payAmt;
    rr.getCell(5).value = x.refQty; rr.getCell(6).value = x.refAmt;
    rr.getCell(7).value = x.doneQty; rr.getCell(8).value = x.baseQty;
    rr.getCell(9).value = x.price; rr.getCell(10).value = x.share;
    rr.getCell(11).value = f(`ROUND(H${rd}*I${rd}*J${rd},2)`, x.payable);
    rr.getCell(12).value = x.mapped ? '待对账' : '未映射';
    for (const c of [2, 9, 10]) rr.getCell(c).fill = inputFill;
    rr.getCell(11).fill = calcFill;
    if (!x.mapped) rr.getCell(12).fill = warnFill;
    for (let c = 1; c <= 12; c++) { rr.getCell(c).border = border; if (c >= 3) rr.getCell(c).alignment = { horizontal: 'right' }; }
    for (const c of [4, 6, 9, 11]) rr.getCell(c).numFmt = money;
    rr.getCell(10).numFmt = '0%';
    rd++;
  }
  for (let i = 0; i < 5; i++) {
    const rr = wsD.getRow(rd);
    rr.getCell(11).value = f(`IF($A${rd}="","",ROUND(H${rd}*I${rd}*J${rd},2))`, '');
    for (let c = 1; c <= 12; c++) { rr.getCell(c).border = border; if ([2, 9, 10].includes(c)) rr.getCell(c).fill = inputFill; }
    rr.getCell(11).fill = calcFill;
    for (const c of [4, 6, 9, 11]) rr.getCell(c).numFmt = money;
    rr.getCell(10).numFmt = '0%';
    rd++;
  }
  const D_LAST = rd - 1, D_TOT = rd;
  wsD.getCell('A' + D_TOT).value = '合计';
  const dTot = {
    C: supplier.costRows.reduce((s, x) => s + x.payQty, 0),
    D: r2(supplier.costRows.reduce((s, x) => s + x.payAmt, 0)),
    E: supplier.costRows.reduce((s, x) => s + x.refQty, 0),
    F: r2(supplier.costRows.reduce((s, x) => s + x.refAmt, 0)),
    G: supplier.costRows.reduce((s, x) => s + x.doneQty, 0),
    H: supplier.totalBaseQty,
    K: supplier.totalPayable,
  };
  for (const c of ['C', 'D', 'E', 'F', 'G', 'H', 'K']) {
    wsD.getCell(c + D_TOT).value = f(`SUM(${c}4:${c}${D_LAST})`, dTot[c]);
    if (['D', 'F', 'K'].includes(c)) wsD.getCell(c + D_TOT).numFmt = money;
  }
  for (let c = 1; c <= 12; c++) { const cc = wsD.getRow(D_TOT).getCell(c); cc.border = border; cc.font = { bold: true }; cc.fill = calcFill; }
  const dn = D_TOT + 2;
  wsD.getCell('A' + dn).value = '用法：① 黄格手工填写「供应商」「结算价」「分成比例」；② 新增供应商直接加行填商品、件数、结算价，应付货款自动算；③ 应结算件数默认取「净完成件数」（退款关闭件不计），若某供应商按支付件数结算，请在该行单独改为支付件数。';
  wsD.getCell('A' + dn).font = { size: 9, color: { argb: 'FFB45309' } };
  wsD.getCell('A' + (dn + 1)).value = `取价来源：配置 productMap（共 ${supplier.mapCount} 条映射）。商品名称须与${plat}后台/订单数据完全一致，否则显示「未映射」且结算价按 0 计。`;
  wsD.getCell('A' + (dn + 1)).font = { size: 9, color: { argb: 'FF6B7280' } };

  // ---- 3. 供应商结算汇总 ----
  const wsE = mkSheet(SUM_SHEET, `${mi.cn} 供应商结算汇总（按供应商归集 · 利润表直接引用本表合计）`,
    '本期应付自动从「' + DET + '」按供应商 SUMIF 归集；新增供应商只需在下方空行填名称',
    [{ width: 12 }, { width: 22 }, { width: 10 }, { width: 13 }, { width: 15 }, { width: 15 }, { width: 12 }, { width: 15 }, { width: 28 }]);
  headRow(wsE, 3, ['供应商编码', '供应商', '商品数', '应结算件数', '本期应付货款', '期初应付余额', '本期已付', '期末应付余额', '备注']);
  for (let i = 0; i < SUP_ROWS; i++) {
    const s = supplier.supAgg[i]; const r = 4 + i; const rr = wsE.getRow(r);
    rr.getCell(1).value = s ? s.code : null;
    rr.getCell(2).value = s ? s.name : null;
    rr.getCell(3).value = f(`IF($B${r}="","",COUNTIF('${DET}'!$B$4:$B$${D_LAST},$B${r}))`, s ? s.prodCnt : '');
    rr.getCell(4).value = f(`IF($B${r}="","",SUMIF('${DET}'!$B$4:$B$${D_LAST},$B${r},'${DET}'!$H$4:$H$${D_LAST}))`, s ? s.qty : '');
    rr.getCell(5).value = f(`IF($B${r}="","",SUMIF('${DET}'!$B$4:$B$${D_LAST},$B${r},'${DET}'!$K$4:$K$${D_LAST}))`, s ? s.payable : '');
    rr.getCell(6).value = s ? 0 : null;
    rr.getCell(7).value = s ? 0 : null;
    rr.getCell(8).value = f(`IF($B${r}="","",F${r}+E${r}-G${r})`, s ? s.payable : '');
    rr.getCell(9).value = s ? (s.status || '待与供应商对账确认') : '';
    for (let c = 1; c <= 9; c++) rr.getCell(c).border = border;
    for (const c of [5, 6, 7, 8]) rr.getCell(c).numFmt = money;
    rr.getCell(5).fill = calcFill;
    if (!s) { rr.getCell(2).fill = inputFill; rr.getCell(6).fill = inputFill; rr.getCell(7).fill = inputFill; }
  }
  wsE.getCell('B' + E_TOT).value = '合计';
  const eTot = { C: supplier.supAgg.reduce((a, x) => a + x.prodCnt, 0), D: supplier.totalBaseQty, E: supplier.totalPayable, F: 0, G: 0, H: supplier.totalPayable };
  for (const c of ['C', 'D', 'E', 'F', 'G', 'H']) {
    const cc = wsE.getCell(c + E_TOT);
    cc.value = f(`SUM(${c}4:${c}${E_TOT - 1})`, eTot[c]);
    if (!['C', 'D'].includes(c)) cc.numFmt = money;
  }
  for (let c = 1; c <= 9; c++) { const cc = wsE.getRow(E_TOT).getCell(c); cc.border = border; cc.font = { bold: true }; cc.fill = calcFill; }
  const en = E_TOT + 2;
  wsE.getCell('A' + en).value = '用法：在「供应商」列填入名称（须与商品级结算表一致），商品数/件数/本期应付自动归集；「期初应付余额」「本期已付」为手工填写格。';
  wsE.getCell('A' + en).font = { size: 9, color: { argb: 'FFB45309' } };
  wsE.getCell('A' + (en + 1)).value = '口径：本月成本 = 本期应付货款（权责发生制）；实际打款只冲减「本期已付」；「期末应付余额」是对供应商的欠款（负债），不是当月费用。';
  wsE.getCell('A' + (en + 1)).font = { size: 9, color: { argb: 'FF6B7280' } };

  // ---- 填充利润表本体 ----
  const shopLabel = cfg.shopName ? `「${cfg.shopName}」` : '';
  ws1.getCell('B2').value = `公司内部利润表 · ${plat}自营店铺${shopLabel}`;
  ws1.getCell('B2').style = titleStyle;
  ws1.getCell('B3').value = `期间：${mi.cn}    收入口径：结算口径（平台实绩，逐单精确，${settle.cnt}单）    商品成本：供应商结算价    生成：${new Date().toISOString().slice(0, 10)}`;
  ws1.getCell('B3').font = { size: 9, color: { argb: 'FF6B7280' } };
  let r1 = 5;
  const row1 = (label, value, o = {}) => {
    r1++;
    ws1.getCell('B' + r1).value = label;
    const c = ws1.getCell('C' + r1);
    if (value !== null && value !== undefined) c.value = value;
    c.numFmt = o.pct ? pct : money; c.alignment = { horizontal: 'right' };
    if (o.bold) { ws1.getCell('B' + r1).font = { bold: true }; c.font = { bold: true }; }
    if (o.section) ws1.getCell('B' + r1).font = { bold: true, color: { argb: 'FF1E3A8A' } };
    if (o.note) { ws1.getCell('E' + r1).value = o.note; ws1.getCell('E' + r1).font = { size: 9, color: { argb: 'FF9CA3AF' } }; }
    if (o.border) { ws1.getCell('B' + r1).border = border; c.border = border; }
    return r1;
  };
  row1('一、货款收入', null, { section: true });
  const R_PAY = row1(`用户实付（${mi.cn}结算 ${settle.cnt} 单）`, C(settle.pay), { note: '结算明细逐单汇总' });
  const R_SUB = row1('加：平台补贴', C(settle.subsidy), {});
  const R_REF = settle.refund > 0
    ? row1('减：结算退款（结算前/后用户退款）', C(-settle.refund), { note: '结算明细逐单给出，按单冲减收入' })
    : 0;
  const R_INC = row1('结算收入', null, { bold: true, border: true });
  ws1.getCell('C' + R_INC).value = f(R_REF ? `C${R_PAY}+C${R_SUB}+C${R_REF}` : `C${R_PAY}+C${R_SUB}`, r2(settle.income));
  row1('二、平台费用（逐单精确）', null, { section: true });
  const R_FEE = row1(`平台服务费${settle.feeRateVals.length === 1 ? `（${settle.feeRatePct}%）` : ''}`, C(settle.fee), {
    note: (settle.feeIncludesRefund && settle.feeRefundPortion)
      ? `已剔除该字段内含的结算退款 ${settle.feeRefundPortion.toFixed(2)} 元（平台给的支出总额为 ${settle.feeTotal.toFixed(2)}，退款在收入侧单列）`
      : (settle.feeRateVals.length === 1 ? '全单统一费率' : '按逐单实绩汇总'),
  });
  const R_COMM = row1('达人/渠道佣金', C(settle.commission), { note: settle.singleChannel ? `${settle.cnt}单来自「${settle.singleChannel}」` : '多渠道按逐单实绩汇总' });
  const R_NET = row1('货款净收益', null, { bold: true, border: true });
  ws1.getCell('C' + R_NET).value = f(`C${R_INC}+C${R_FEE}+C${R_COMM}`, r2(settle.net));
  const R_COMMR = row1('综合佣金率', null, { pct: true });
  ws1.getCell('C' + R_COMMR).value = f(`IF(C${R_PAY}=0,0,-C${R_COMM}/C${R_PAY})`, settle.commRate);
  row1('三、其他平台扣费（资金流水实绩）', null, { section: true });
  const feeRefs = [];
  for (const fg of R.otherFees) {
    const r = row1(fg.count ? `${fg.label}（${fg.count}笔）` : fg.label, C(fg.amount), { note: fg.note });
    feeRefs.push(`C${r}`);
  }
  const R_ADV = row1(R.adLabelFinal || adapter.adLabel || '推广费', C(R.adv.amount), { note: R.adv.note });
  feeRefs.push(`C${R_ADV}`);
  const R_PLAT_NET = row1('平台侧净流入', null, { bold: true, border: true });
  ws1.getCell('C' + R_PLAT_NET).value = f(`C${R_NET}+${feeRefs.join('+')}`, r2(R.platNet));
  row1('四、商品成本（供应商结算）', null, { section: true });
  const R_QTY = row1(`应结算件数（${mi.cn}，${supplier.totalBaseQty} 件）`, supplier.totalBaseQty, { note: `明细见「${DET}」，按供应商归集见「${SUM_SHEET}」` });
  const R_COST = row1('应付供应商货款', null, { note: `= ${SUM_SHEET} 本期应付合计（当前 ${supplier.supAgg.length} 家供应商）` });
  ws1.getCell('C' + R_COST).value = f(`'${SUM_SHEET}'!E${E_TOT}`, supplier.totalPayable);
  row1('五、经营利润', null, { section: true });
  const R_NP = row1('经营净利润（未含人力/房租等固定费用）', null, { bold: true, border: true });
  ws1.getCell('C' + R_NP).value = f(`C${R_PLAT_NET}-C${R_COST}`, R.np);
  const R_NPM = row1('净利率（对用户实付）', null, { pct: true, border: true });
  ws1.getCell('C' + R_NPM).value = f(`IF(C${R_PAY}=0,0,C${R_NP}/C${R_PAY})`, R.npm);
  const R_UNIT = row1(`单均经营净利（按 ${settle.cnt} 单结算）`, null, {});
  ws1.getCell('C' + R_UNIT).value = f(`IF(${settle.cnt}=0,0,C${R_NP}/${settle.cnt})`, R.unitNp);
  r1 += 1;
  const feeTotalAbs = r2(Math.abs(settle.fee) + Math.abs(settle.commission) + R.otherFees.reduce((s, x) => s + Math.abs(x.amount), 0) + Math.abs(R.adv.amount));
  const ratioNotes = [
    `关键比率：商品成本率（供应商货款/用户实付） ${settle.pay ? (supplier.totalPayable / settle.pay * 100).toFixed(2) : '-'}%　|　平台费用合计率 ${settle.pay ? (feeTotalAbs / settle.pay * 100).toFixed(2) : '-'}%　|　单件供货成本 ${supplier.totalBaseQty ? (supplier.totalPayable / supplier.totalBaseQty).toFixed(2) : '-'} 元`,
  ];
  if (R.refRows.length) ratioNotes.push(`参考：${R.refRows.map((x) => `${x.label} ¥${x.amount.toFixed(2)}（${x.note}）`).join('；')}。`);
  ratioNotes.push(`口径与来源见「数据口径说明」；趋势与备查表见《${backupFileName}》。`);
  for (const l of ratioNotes) { r1++; ws1.getCell('B' + r1).value = l; ws1.getCell('B' + r1).font = { size: 9, color: { argb: 'FF9CA3AF' } }; }

  // ---- 4. 结算明细 ----
  const stl = R.settlements;
  const ws3 = mkSheet(`结算明细-${mi.short}`, `${mi.cn} 结算明细（${stl.length}单，逐单精确 · 收入底稿）`,
    '来源：平台结算/账单明细；金额单位：元；利润表收入类数字均可回溯至此',
    [{ width: 22 }, { width: 19 }, { width: 19 }, { width: 32 }, { width: 20 }, { width: 12 }, { width: 12 }, { width: 12 }, { width: 12 }, { width: 10 }, { width: 12 }]);
  headRow(ws3, 3, ['订单号', '下单时间', '结算时间', '商品', '渠道/达人', '用户实付',
    settle.feeIncludesRefund ? '平台费用(含退款)' : '平台服务费', '达人佣金', '净收益', '服务费率', '结算退款']);
  let r3 = 4;
  for (const s of stl) {
    ws3.getCell('A' + r3).value = s.orderId || '';
    ws3.getCell('B' + r3).value = s.orderTime;
    ws3.getCell('C' + r3).value = s.settleTime;
    ws3.getCell('D' + r3).value = s.productName;
    ws3.getCell('E' + r3).value = s.channel || '自播';
    ws3.getCell('F' + r3).value = s.payAmount;
    ws3.getCell('G' + r3).value = -s.platformFee;
    ws3.getCell('H' + r3).value = -s.commission;
    ws3.getCell('I' + r3).value = s.netEarning;
    ws3.getCell('J' + r3).value = s.platformFeeRate == null ? '' : s.platformFeeRate + '%';
    ws3.getCell('K' + r3).value = s.refundAmount ? -s.refundAmount : '';
    for (const col of ['F', 'G', 'H', 'I', 'K']) ws3.getCell(col + r3).numFmt = money;
    r3++;
  }
  ws3.getCell('E' + r3).value = '合计'; ws3.getCell('E' + r3).font = { bold: true };
  for (const col of ['F', 'G', 'H', 'I', 'K']) {
    const c = ws3.getCell(col + r3);
    c.value = f(`SUM(${col}4:${col}${r3 - 1})`, col === 'F' ? settle.pay : col === 'G' ? settle.fee : col === 'H' ? settle.commission : col === 'K' ? r2(-settle.refund) : r2(settle.net));
    c.numFmt = money; c.font = { bold: true };
  }

  // ---- 5. 费用账单明细 ----
  const ws4 = mkSheet(`费用账单明细-${mi.short}`, `${mi.cn} 费用账单明细（${R.fees.length}条资金流水 · 费用底稿）`,
    '来源：平台资金账单/账户流水；出账为扣款、入账为到账；提现等资金调拨类科目已标注但不计入利润表',
    [{ width: 8 }, { width: 18 }, { width: 24 }, { width: 34 }, { width: 10 }, { width: 13 }, { width: 24 }, { width: 16 }]);
  headRow(ws4, 3, ['序号', '动账时间', '费用科目', '说明', '方向', '金额', '关联单号', '账户']);
  let r4 = 4, i4 = 0;
  for (const c of R.fees) {
    i4++;
    ws4.getCell('A' + r4).value = i4;
    ws4.getCell('B' + r4).value = c.time;
    ws4.getCell('C' + r4).value = c.category || '其他';
    ws4.getCell('D' + r4).value = c.remark;
    ws4.getCell('E' + r4).value = c.direction;
    ws4.getCell('F' + r4).value = c.amount; ws4.getCell('F' + r4).numFmt = money;
    ws4.getCell('G' + r4).value = c.orderId;
    ws4.getCell('H' + r4).value = c.account;
    r4++;
  }

  // ---- 6. 数据口径说明 ----
  const ws8 = wb.addWorksheet('数据口径说明', { views: [{ showGridLines: false }] });
  ws8.columns = [{ width: 132 }];
  const notes = [
    `数据口径与来源说明（${mi.cn}）`,
    '',
    `一、本文件包含 ${wb.worksheets.length + 0} 张表（生成时含本页）`,
    `  1. 内部利润表-${mi.cn} —— 主交付物，公式联动，改上游自动重算`,
    `  2. ${SUM_SHEET} —— 按供应商归集，利润表「应付供应商货款」直接引用本表合计`,
    `  3. ${DET} —— 结算明细层，供应商与结算价可手工填写，加行即支持多供应商`,
    `  4. 结算明细-${mi.short} —— 收入底稿（${stl.length} 单逐单）`,
    `  5. 费用账单明细-${mi.short} —— 费用底稿（${R.fees.length} 条资金流水）`,
    `  6. 数据口径说明 —— 本页`,
    `  · 备查表见《${backupFileName}》。`,
    '',
    `二、数据来源（适配器：${adapter.name} / ${plat}）`,
    `  · 采集方式：${model.meta.method || ({ file: '平台导出文件导入', openapi: '官方开放 API 直连' }[adapter.kind] || '浏览器自动化采集')}`,
    ...(model.meta.sources && model.meta.sources.length
      ? model.meta.sources.map((s) => `  · ${s}`)
      : [
        `  · 订单数据：${model.orders.length} 单（全量）`,
        `  · 结算明细（逐单）：本期 ${stl.length} 单`,
        `  · 费用账单（资金流水）：本期 ${R.fees.length} 条`,
        `  · 广告消耗：${R.adv.note}`,
      ]),
    `  · 供应商结算价：配置项 productMap（共 ${supplier.mapCount} 条映射）`,
    ...(adapter.notes || []).map((n) => `  · 【平台口径提示】${n}`),
    '',
    '三、两个口径',
    `  · 结算口径（利润表主口径）：按货款实际结算月份归属，是真实到账资金。${mi.cn}：用户实付 ${settle.pay.toFixed(2)} + 补贴 ${settle.subsidy.toFixed(2)}${settle.refund > 0 ? ` − 结算退款 ${settle.refund.toFixed(2)}` : ''}，货款净收益 ${settle.net.toFixed(2)}。`,
    `  · 订单口径（经营分析）：按下单月份归属。${mi.cn}：支付 ${orderCaliber.paidAmt.toFixed(2)}（${orderCaliber.paidCnt}单），退款 ${orderCaliber.refundAmt.toFixed(2)}（${orderCaliber.refundCnt}单，${(orderCaliber.refRate * 100).toFixed(1)}%），净成交 ${orderCaliber.doneAmt.toFixed(2)}（${orderCaliber.doneCnt}单）。详见备查文件。`,
    '  · 两口径存在账期错配（平台通常在确认收货 + 售后期结束后才结算），同月金额不同属正常现象。供应商结算量采用订单口径。',
    '',
    `四、${mi.cn} 利润表（结算口径，含供应商成本）`,
    `  结算收入 ${settle.income.toFixed(2)} → 减平台服务费 ${Math.abs(settle.fee).toFixed(2)}、达人/渠道佣金 ${Math.abs(settle.commission).toFixed(2)} → 货款净收益 ${settle.net.toFixed(2)}`,
    ...(R.otherFees.length
      ? [`  → 减${R.otherFees.map((x) => `${x.label} ${Math.abs(x.amount).toFixed(2)}`).join('、')}、${R.adLabelFinal} ${Math.abs(R.adv.amount).toFixed(2)} → 平台侧净流入 ${R.platNet.toFixed(2)}`]
      : [`  → ${R.adLabelFinal} ${Math.abs(R.adv.amount).toFixed(2)} → 平台侧净流入 ${R.platNet.toFixed(2)}`]),
    `  → 减应付供应商货款 ${supplier.totalPayable.toFixed(2)}（${supplier.totalBaseQty}件）→ 经营净利润 ${R.np.toFixed(2)}，净利率 ${(R.npm * 100).toFixed(2)}%`,
    '',
    '五、多供应商用法（3 步）',
    `  ① 在「${DET}」加行：填商品名称、供应商、支付/退款件数、应结算件数、结算价、分成比例`,
    `  ② 在「${SUM_SHEET}」空白行填该供应商名称（须与上表一致），并填期初应付余额、本期已付`,
    '  ③ 利润表「应付供应商货款」自动取汇总表合计，无需改动主表',
    '',
    '六、重要假设与待确认项',
    `  · 供应商结算量按「${(cfg.productMap[0] || {}).caliber || '净完成件数'}」计；若合同按支付件数结算（退款不冲回），应付货款会显著变化，需按供应商逐家确认`,
    '  · 结算价假设为「元/件」，未做价税分离；若为含税价需换算为不含税成本（÷(1+税率)），税额单列',
    '  · 供应商账期与已付金额若未提供：「期初应付余额」「本期已付」暂列 0，期末应付 = 本期应付',
    '  · 未含固定费用：人力、房租、软件订阅、站外合作费、税费等，需在公司总账层面分摊',
    '  · 结算退款（结算前/后用户退款）已按结算明细逐单冲减收入；若平台的「平台费用」字段本身已含退款（如微信小店的支出总额 expenseAmount），导入时会把其中退款部分剔除，保证同一笔退款只扣一次',
    `  · 广告费归属期间：${R.adv.note}`,
  ];
  if (supplier.unmapped.length) {
    notes.push('', `七、⚠ 未映射商品（${supplier.unmapped.length} 个，结算价按 0 计，应付货款被低估）`);
    for (const u of supplier.unmapped) notes.push(`  · ${u.name}（应结算 ${u.baseQty} 件，支付金额 ${u.payAmt.toFixed(2)}）→ 需在 productMap 补充结算价`);
  }
  if (R.warnings.length) {
    notes.push('', `${supplier.unmapped.length ? '八' : '七'}、⚠ 数据完整性告警（自动生成）`);
    for (const w of R.warnings) notes.push(`  · ${w}`);
  }
  notes.push(
    '',
    `${['七', '八'][supplier.unmapped.length ? 1 : 0]}、风险提示（自动生成，供人工判断）`,
    ...R.risks.map((r) => `  · ${r.label}：${r.value}${r.level === 'high' ? '　← 需关注' : ''}`),
  );
  notes.forEach((t, i) => {
    const c = ws8.getCell('A' + (i + 1));
    c.value = t;
    c.font = i === 0 ? { bold: true, size: 13 } : { size: 10 };
    c.alignment = { wrapText: true, vertical: 'top' };
  });

  const mainPath = path.join(cfg.outDir, mainFileName);
  await wb.xlsx.writeFile(mainPath);

  /* ================================================================ *
   * 备查文件
   * ================================================================ */
  const wb2 = new EJS.Workbook();
  wb2.creator = '凯旋创智 · 抖店核算 · ' + plat;
  const h2 = mkHelper(wb2);
  const MAP = cfg.productMap || [];
  const SUPPLIERS = cfg.suppliers || [];

  // A. 商品-供应商映射
  const wA = h2.mkSheet('商品-供应商映射', '商品-供应商映射（主数据 · 备查）',
    '每行 = 一个「商品 × 供应商」组合；同一商品多供应商供货时拆多行并填分成比例（合计 = 100%）',
    [{ width: 22 }, { width: 34 }, { width: 12 }, { width: 16 }, { width: 15 }, { width: 11 }, { width: 16 }, { width: 12 }, { width: 28 }, { width: 26 }]);
  h2.headRow(wA, 3, ['商品ID', '平台商品名称', '供应商编码', '供应商名称', '结算价(元/件)', '分成比例', '计价口径', '生效日期', '供应商文件商品名', '备注']);
  for (let i = 0; i < MAP.length + 5; i++) {
    const m = MAP[i]; const rr = wA.getRow(4 + i);
    if (m) {
      rr.getCell(1).value = m.pid || ''; rr.getCell(2).value = m.pname || '';
      rr.getCell(3).value = m.supCode || ''; rr.getCell(4).value = m.supName || '';
      rr.getCell(5).value = num(m.price); rr.getCell(5).numFmt = money;
      rr.getCell(6).value = m.share == null ? 1 : num(m.share); rr.getCell(6).numFmt = '0%';
      rr.getCell(7).value = m.caliber || '净完成件数';
      rr.getCell(8).value = m.from || ''; rr.getCell(9).value = m.srcName || ''; rr.getCell(10).value = m.note || '';
      for (let c = 1; c <= 10; c++) rr.getCell(c).border = border;
    } else {
      for (let c = 1; c <= 10; c++) { rr.getCell(c).fill = inputFill; rr.getCell(c).border = border; }
    }
  }
  const wAn = 4 + MAP.length + 6;
  wA.getCell('A' + wAn).value = '规则：① 商品名称须与平台后台/订单数据完全一致；② 同一商品多供应商供货时拆多行、分成比例合计 100%；③ 结算价变动新增一行并注明生效日期。';
  wA.getCell('A' + wAn).font = { size: 9, color: { argb: 'FFB45309' } };

  // B. 供应商档案
  const wB = h2.mkSheet('供应商档案', '供应商档案（主数据 · 备查）', '维护供应商基本信息与默认结算规则；一个供应商一行',
    [{ width: 12 }, { width: 22 }, { width: 14 }, { width: 16 }, { width: 14 }, { width: 12 }, { width: 10 }, { width: 12 }, { width: 34 }]);
  h2.headRow(wB, 3, ['供应商编码', '供应商名称', '结算周期', '默认计价口径', '账期', '是否含税价', '税率', '合作状态', '备注']);
  for (let i = 0; i < SUPPLIERS.length + 3; i++) {
    const s = SUPPLIERS[i]; const rr = wB.getRow(4 + i);
    if (s) {
      rr.getCell(1).value = s.code; rr.getCell(2).value = s.name; rr.getCell(3).value = s.cycle || '月度';
      rr.getCell(4).value = s.caliber || '净完成件数'; rr.getCell(5).value = s.payTerm || '';
      rr.getCell(6).value = s.taxed || ''; rr.getCell(7).value = num(s.taxRate); rr.getCell(7).numFmt = '0%';
      rr.getCell(8).value = s.status || '合作中'; rr.getCell(9).value = s.note || '';
      for (let c = 1; c <= 9; c++) rr.getCell(c).border = border;
    } else {
      for (let c = 1; c <= 9; c++) { rr.getCell(c).fill = inputFill; rr.getCell(c).border = border; }
    }
  }

  // C. 供应商价格表
  const wC = h2.mkSheet('供应商价格表', '供应商结算价台账（价格来源留痕）', '来自配置 productMap，建议同时保留供应商提供的价格文件原件',
    [{ width: 16 }, { width: 34 }, { width: 12 }, { width: 15 }, { width: 40 }]);
  h2.headRow(wC, 3, ['供应商', '商品名称', '状态', '结算价(元/件)', '对应平台商品']);
  MAP.forEach((m, i) => {
    const rr = wC.getRow(4 + i);
    rr.getCell(1).value = m.supName || ''; rr.getCell(2).value = m.srcName || m.pname || '';
    rr.getCell(3).value = '已上架'; rr.getCell(4).value = num(m.price); rr.getCell(4).numFmt = money;
    rr.getCell(5).value = m.pname || '';
    for (let c = 1; c <= 5; c++) rr.getCell(c).border = border;
  });

  // D. 单件经济模型
  const wD = h2.mkSheet('单件经济模型', `单件经济模型（${mi.cn} · 元/件 · 选品定价用）`,
    '单件净贡献 = 单均实付 − 平台服务费 − 佣金 − 物流/配送费 − 结算价',
    [{ width: 4 }, { width: 34 }, { width: 11 }, { width: 12 }, { width: 15 }, { width: 12 }, { width: 11 }, { width: 12 }, { width: 13 }, { width: 11 }, { width: 14 }]);
  ['C3', 'D3', 'E3', 'F3', 'G3', 'H3', 'I3', 'J3', 'K3'].forEach((a, i) => {
    wD.getCell(a).value = ['净完成件数', '单均实付', '平台服务费', '达人佣金', '物流/配送费', '结算价', '单件净贡献', '毛利率', '供应商'][i];
    wD.getCell(a).fill = headerFill; wD.getCell(a).font = headerFont; wD.getCell(a).border = border;
  });
  let r9 = 4;
  for (const x of supplier.costRows) {
    const bp = (agg.byProduct || {})[x.name];
    const unit = x.doneQty ? r2(x.doneAmt / x.doneQty) : (x.payQty ? r2(x.payAmt / x.payQty) : 0);
    const fee = r2(unit * settle.feeRate);
    const comm = bp && bp.pay ? r2(unit * (bp.comm / bp.pay)) : 0;
    const dlv = R.logisticsPerUnit;
    const contrib = r2(unit - fee - comm - dlv - x.price * x.share);
    wD.getCell('B' + r9).value = x.name;
    wD.getCell('C' + r9).value = x.doneQty; wD.getCell('C' + r9).numFmt = '0';
    wD.getCell('D' + r9).value = unit;
    wD.getCell('E' + r9).value = -fee; wD.getCell('F' + r9).value = -comm;
    wD.getCell('G' + r9).value = -dlv; wD.getCell('H' + r9).value = -r2(x.price * x.share);
    wD.getCell('I' + r9).value = contrib; wD.getCell('J' + r9).value = unit ? contrib / unit : 0;
    wD.getCell('K' + r9).value = x.supName || '未映射';
    for (const c of ['D', 'E', 'F', 'G', 'H', 'I']) wD.getCell(c + r9).numFmt = money;
    wD.getCell('J' + r9).numFmt = '0.0%';
    wD.getCell('I' + r9).font = { bold: true, color: { argb: contrib >= 0 ? 'FF047857' : 'FFB91C1C' } };
    for (let c = 2; c <= 11; c++) wD.getRow(r9).getCell(c).border = border;
    r9++;
  }
  wD.getCell('B' + (r9 + 1)).value = '注：单件净贡献为负的商品不建议继续投放；退款率高的商品即使单件为正，也会因退款占用佣金与流量而实际亏损。';
  wD.getCell('B' + (r9 + 1)).font = { size: 9, color: { argb: 'FFB45309' } };

  // E. 订单口径经营分析
  const wE = h2.mkSheet(`订单口径经营分析-${mi.short}`, `${mi.cn} 订单经营口径分析（按下单时间归属 · 备查）`,
    '与结算口径存在账期错配；平台费用为按实绩费率折算的估算值，精确值以主文件结算口径为准',
    [{ width: 4 }, { width: 36 }, { width: 12 }, { width: 13 }, { width: 12 }, { width: 13 }, { width: 12 }, { width: 12 }, { width: 40 }]);
  let r2r = 4;
  const row2 = (label, a, b, note) => {
    wE.getCell('B' + r2r).value = label;
    if (a != null) { wE.getCell('C' + r2r).value = a; wE.getCell('C' + r2r).numFmt = '0'; }
    if (b != null) { wE.getCell('D' + r2r).value = b; wE.getCell('D' + r2r).numFmt = money; }
    if (note) { wE.getCell('I' + r2r).value = note; wE.getCell('I' + r2r).font = { size: 9, color: { argb: 'FF9CA3AF' } }; }
    r2r++;
  };
  wE.getCell('C3').value = '笔数'; wE.getCell('D3').value = '金额(元)';
  wE.getCell('C3').font = headerFont; wE.getCell('D3').font = headerFont;
  row2('支付订单（当月下单且支付）', orderCaliber.paidCnt, orderCaliber.paidAmt);
  row2('其中：已完成（净成交）', orderCaliber.doneCnt, orderCaliber.doneAmt);
  row2('其中：已关闭（退款/取消）', orderCaliber.refundCnt, orderCaliber.refundAmt, `退款率 ${(orderCaliber.refRate * 100).toFixed(1)}%`);
  r2r++;
  wE.getCell('B' + r2r).value = '平台费用估算（仅供参考，精确值见主文件）';
  wE.getCell('B' + r2r).font = { bold: true, color: { argb: 'FF1E3A8A' } }; r2r++;
  const estRows = [
    [`平台服务费（${settle.feeRatePct}%）`, -r2(orderCaliber.doneAmt * settle.feeRate)],
    [`达人/渠道佣金（实绩综合费率 ${(settle.commRate * 100).toFixed(2)}%）`, -r2(orderCaliber.doneAmt * settle.commRate)],
  ];
  for (const fg of R.otherFees) estRows.push([`${fg.label}（按实绩折算）`, -Math.abs(fg.amount)]);
  estRows.push([R.adLabelFinal || adapter.adLabel || '推广费', R.adv.amount]);
  estRows.push([`应付供应商货款（${(cfg.productMap[0] || {}).caliber || '净完成件数'}结算）`, -supplier.totalPayable]);
  for (const [l, v] of estRows) { wE.getCell('B' + r2r).value = l; wE.getCell('D' + r2r).value = v; wE.getCell('D' + r2r).numFmt = money; r2r++; }
  const omNet = r2(orderCaliber.doneAmt + estRows.reduce((s, [, v]) => s + v, 0));
  wE.getCell('B' + r2r).value = '订单口径经营净利'; wE.getCell('B' + r2r).font = { bold: true };
  wE.getCell('D' + r2r).value = omNet; wE.getCell('D' + r2r).numFmt = money; wE.getCell('D' + r2r).font = { bold: true };
  r2r += 2;
  wE.getCell('B' + r2r).value = `商品维度（${mi.cn}）`;
  wE.getCell('B' + r2r).font = { bold: true, color: { argb: 'FF1E3A8A' } }; r2r++;
  h2.headRow(wE, r2r, ['', '商品', '支付件数', '支付金额', '完成件数', '完成金额', '退款件数', '退款金额']);
  for (const c of ['D', 'F', 'H']) wE.getCell(c + r2r).numFmt = 'General';
  r2r++;
  for (const x of supplier.costRows) {
    wE.getCell('B' + r2r).value = x.name;
    wE.getCell('C' + r2r).value = x.payQty;
    wE.getCell('D' + r2r).value = x.payAmt; wE.getCell('D' + r2r).numFmt = money;
    wE.getCell('E' + r2r).value = x.doneQty;
    wE.getCell('F' + r2r).value = r2(x.doneAmt); wE.getCell('F' + r2r).numFmt = money;
    wE.getCell('G' + r2r).value = x.refQty;
    wE.getCell('H' + r2r).value = x.refAmt; wE.getCell('H' + r2r).numFmt = money;
    r2r++;
  }

  // F. 费用科目汇总（多月对比）
  const wF = h2.mkSheet('费用科目汇总', '费用科目汇总（资金流水口径 · 多月对比 · 趋势备查）',
    '按费用科目聚合；提现等资金调拨类科目请在配置中标记为不计入',
    [{ width: 26 }, { width: 11 }, { width: 14 }, { width: 11 }, { width: 14 }, { width: 11 }, { width: 14 }]);
  const allMonths = [...new Set(model.fees.map((x) => (x.time || '').slice(0, 7)).filter(Boolean))].sort();
  const cmpMonths = (allMonths.length ? allMonths : (cfg.months || [])).slice(-3);
  const heads = ['费用科目'];
  for (const m of cmpMonths) heads.push(`${Number(m.split('-')[1])}月笔数`, `${Number(m.split('-')[1])}月金额`);
  if (cmpMonths.length) h2.headRow(wF, 3, heads);
  const typeAgg = {};
  for (const c of model.fees) {
    const m = (c.time || '').slice(0, 7);
    if (!cmpMonths.includes(m)) continue;
    const t = c.category || '其他';
    (typeAgg[t] ||= {})[m] = (typeAgg[t][m] || { n: 0, amt: 0 });
    typeAgg[t][m].n++; typeAgg[t][m].amt = r2(typeAgg[t][m].amt + c.amount);
  }
  const lastM = cmpMonths[cmpMonths.length - 1];
  let r5 = 4;
  for (const t of Object.keys(typeAgg).sort((a, b) => Math.abs(((typeAgg[b][lastM] || {}).amt) || 0) - Math.abs(((typeAgg[a][lastM] || {}).amt) || 0))) {
    wF.getCell('A' + r5).value = t;
    cmpMonths.forEach((m, idx) => {
      const v = typeAgg[t][m] || { n: 0, amt: 0 };
      wF.getRow(r5).getCell(2 + idx * 2).value = v.n;
      const ac = wF.getRow(r5).getCell(3 + idx * 2);
      ac.value = v.amt; ac.numFmt = money;
    });
    r5++;
  }

  // G. 结算月度汇总（平台实绩，可选）
  const sm = model.settleMonths || [];
  if (sm.length) {
    const first = sm[0] || {};
    const cols = Object.keys(first);
    const wG = h2.mkSheet('结算月度汇总', `${plat}「结算账单-月汇总」平台实绩（元 · 趋势备查）`,
      '结算滞后于下单，某月结算的货款可能来自上月订单；本表为平台原始返回，字段随平台而异',
      [{ width: 14 }, ...cols.slice(1).map(() => ({ width: 16 }))]);
    h2.headRow(wG, 3, cols);
    sm.forEach((m, idx) => {
      const rr = wG.getRow(4 + idx);
      cols.forEach((k, i) => {
        let v = m[k];
        const isMoney = /amount|fee|commission|earning|income|outcome|pay/i.test(k);
        const isCnt = /cnt|count/i.test(k);
        if (isMoney && typeof v === 'number' && Math.abs(v) > 10000) v = v / 100;   // 分 → 元（适配器可能未换算月汇总）
        const c = rr.getCell(i + 1); c.value = v; c.border = border;
        if (isMoney) c.numFmt = money;
        if (isCnt) c.numFmt = '0';
      });
    });
  }

  const backupPath = path.join(cfg.outDir, backupFileName);
  await wb2.xlsx.writeFile(backupPath);

  return { mainPath, backupPath, mainSheets: wb.worksheets.map((w) => w.name), backupSheets: wb2.worksheets.map((w) => w.name) };
}

module.exports = { render };
