/**
 * 供应商结算单（对外可分发版）—— 平台无关
 *
 * 与主文件的「供应商结算汇总」区别：
 *   · 供应商结算汇总：内部对账用，所有供应商一张表，含内部口径
 *   · 本模块：每个供应商一张**独立单据**，只有该供应商自己的供货明细，可直接发给对方对账/结算
 *
 * 安全边界（本文件是唯一对外的产物，务必守住）：
 *   单据内**绝不出现**平台经营数据——用户实付、平台补贴、平台服务费、达人佣金、
 *   退款金额、净利率、其他供应商、内部利润。默认只给「商品 / 应结算件数 / 结算价 / 应付金额」。
 *   若供应商合同里约定要按支付件数对账，再打开 showQtyDetail（此时才带上件数明细）。
 *
 * 用法：由 10_build_pnl.js 自动调用；也可单独跑
 *   node scripts/engine/statement.js --config ./pnl.config.json
 */
const fs = require('fs');
const path = require('path');
const { resolveModule, r2, num, monthInfo } = require('../lib');

/* ---------------- 样式（对外单据：适合打印，弱化填色） ---------------- */
const money = '#,##0.00';
const border = { top: { style: 'thin' }, left: { style: 'thin' }, bottom: { style: 'thin' }, right: { style: 'thin' } };
const C = { center: { horizontal: 'center', vertical: 'middle' } };
const R = { right: { horizontal: 'right', vertical: 'middle' } };

const safeName = (s) => String(s == null ? '' : s).replace(/[\\/:*?"<>|]/g, '-').replace(/\s+/g, ' ').trim();

/** 人民币金额大写：1234.56 → 壹仟贰佰叁拾肆元伍角陆分 */
function amountToChinese(value) {
  const totalFen = Math.round(Math.abs(Number(value) || 0) * 100);
  if (totalFen === 0) return '零元整';
  const D = '零壹贰叁肆伍陆柒捌玖';
  const SU = ['', '万', '亿', '万亿'];

  let int = Math.floor(totalFen / 100);
  const jiao = Math.floor((totalFen % 100) / 10);
  const fen = totalFen % 10;

  let intStr = '零';
  if (int > 0) {
    intStr = '';
    let secIdx = 0, zeroPending = false;
    while (int > 0) {
      const sec = int % 10000;
      if (sec === 0) {
        if (intStr) zeroPending = true;          // 整节为 0：与右侧之间需要补「零」
      } else {
        const IU = ['', '拾', '佰', '仟'];
        let secStr = '', t = sec, p = 0, pz = false;
        while (t > 0) {
          const d = t % 10;
          if (d === 0) pz = secStr.length > 0;
          else { if (pz) { secStr = '零' + secStr; pz = false; } secStr = D[d] + IU[p] + secStr; }
          t = Math.floor(t / 10); p++;
        }
        // 该节不足四位（如「壹万零壹」里的 0001）或中间有整节为 0 时，节间补零
        const needZero = zeroPending || (sec < 1000 && !!intStr);
        intStr = secStr + SU[secIdx] + (needZero ? '零' : '') + intStr;
        zeroPending = false;
      }
      int = Math.floor(int / 10000); secIdx++;
    }
    intStr = intStr.replace(/零+$/, '');
  }

  let out = intStr + '元';
  if (jiao === 0 && fen === 0) return out + '整';
  if (jiao > 0) out += D[jiao] + '角'; else out += '零';
  if (fen > 0) out += D[fen] + '分';
  return out;
}

/** 次月某天（用于对账截止日）：('2026-09', 20) → '2026-10-20' */
function nextMonthDay(ym, day) {
  const [y, m] = String(ym).split('-').map(Number);
  const d = new Date(y, m, Math.max(1, Math.min(28, Number(day) || 20)));
  const p = (x) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** 配置归一化：兼容旧配置（没有 company / supplierStatement 字段） */
function normalizeOpts(cfg) {
  const co = cfg.company || {};
  const st = cfg.supplierStatement || {};
  return {
    enabled: st.enabled !== false,
    split: st.split !== false,
    dir: st.dir || '供应商结算单',
    title: st.title || '供应商结算单',
    prefix: st.prefix || 'JS',
    dueDay: st.dueDay == null ? 20 : st.dueDay,
    showQtyDetail: !!st.showQtyDetail,
    amountInWords: st.amountInWords !== false,
    signature: st.signature !== false,
    includeEmpty: !!st.includeEmpty,
    footerNote: st.footerNote || '',
    company: {
      name: co.name || cfg.shopName || '',
      taxId: co.taxId || '',
      contact: co.contact || '',
      phone: co.phone || '',
      address: co.address || '',
    },
  };
}

/** 构造一张结算单工作表 */
function fillSheet(ws, ctx) {
  const { sup, rows, o, mi, rm, EJS } = ctx;
  const H = o.showQtyDetail ? 11 : 7;                  // 列数
  const lastCol = String.fromCharCode(64 + H);

  ws.views = [{ showGridLines: false }];
  ws.columns = o.showQtyDetail
    ? [{ width: 6 }, { width: 16 }, { width: 34 }, { width: 13 }, { width: 10 }, { width: 10 }, { width: 11 }, { width: 11 }, { width: 14 }, { width: 10 }, { width: 16 }]
    : [{ width: 6 }, { width: 16 }, { width: 36 }, { width: 13 }, { width: 12 }, { width: 14 }, { width: 10 }, { width: 16 }];

  // 标题
  ws.mergeCells(`A1:${lastCol}1`);
  const t = ws.getCell('A1');
  t.value = o.title;
  t.font = { bold: true, size: 18, color: { argb: 'FF1F2937' } };
  t.alignment = C.center;
  ws.getRow(1).height = 30;

  ws.mergeCells(`A2:${lastCol}2`);
  const sub = ws.getCell('A2');
  sub.value = `${o.company.name || ''}　${mi.cn}　（本单仅供甲乙双方对账结算使用）`;
  sub.font = { size: 10, color: { argb: 'FF6B7280' } };
  sub.alignment = C.center;

  // 单据信息区（左半 / 右半）
  const halfL = Math.ceil(H / 2);
  const L = `A:${String.fromCharCode(64 + halfL)}`;
  const Rg = `${String.fromCharCode(65 + halfL)}:${lastCol}`;
  const docNo = `${o.prefix}-${rm.replace('-', '')}-${sup.code || 'SUP'}`;
  const [y, m] = rm.split('-').map(Number);
  const mLast = new Date(y, m, 0).getDate();
  const info = [
    [`结算单编号：${docNo}`, `制单日期：${new Date().toISOString().slice(0, 10)}`],
    [`甲方（采购方）：${o.company.name || '（待填）'}`, `乙方（供应商）：${sup.name}`],
    [`结算期间：${rm}-01 至 ${rm}-${String(mLast).padStart(2, '0')}`, `供应商编码：${sup.code || ''}`],
    [`结算周期：${sup.cycle || '月度'}　账期：${sup.payTerm || '（待确认）'}`, `联系人 / 电话：${[sup.contact, sup.phone].filter(Boolean).join(' / ') || ''}`],
    [`计价口径：${sup.caliber || (o.caliberDefault) || '净完成件数'}`, `对账截止：${o.dueDay ? nextMonthDay(rm, o.dueDay) : '（待定）'}`],
  ];
  let r = 4;
  for (const [left, right] of info) {
    ws.mergeCells(`${L.split(':')[0]}${r}:${L.split(':')[1]}${r}`);
    ws.mergeCells(`${Rg.split(':')[0]}${r}:${Rg.split(':')[1]}${r}`);
    const lc = ws.getCell(`A${r}`); lc.value = left;
    const rc = ws.getCell(`${String.fromCharCode(65 + halfL)}${r}`); rc.value = right;
    for (const c of [lc, rc]) { c.font = { size: 10 }; c.alignment = { vertical: 'middle' }; }
    r++;
  }

  // 列索引（随 showQtyDetail 变化）
  const PRICE_COL = o.showQtyDetail ? 9 : 6;    // 结算价(元/件)
  const SHARE_COL = PRICE_COL + 1;              // 分成比例
  const AMT_COL = o.showQtyDetail ? 11 : 8;     // 本期应付金额
  const QTY_COL = AMT_COL - 3;                  // 应结算件数（合计件数落在此列）

  // 明细表头
  r++;
  const headRowIdx = r;
  const heads = o.showQtyDetail
    ? ['序号', '商品编码', '商品名称', '计价口径', '支付件数', '退款件数', '净完成件数', '应结算件数', '结算价(元/件)', '分成比例', '本期应付金额(元)']
    : ['序号', '商品编码', '商品名称', '计价口径', '应结算件数', '结算价(元/件)', '分成比例', '本期应付金额(元)'];
  const hr = ws.getRow(headRowIdx);
  heads.forEach((h, i) => {
    const c = hr.getCell(i + 1);
    c.value = h;
    c.fill = { type: 'pattern', pattern: 'solid', fgColor: { argb: 'FFF3F4F6' } };
    c.font = { bold: true, size: 10, color: { argb: 'FF1F2937' } };
    c.alignment = { horizontal: 'center', vertical: 'middle', wrapText: true };
    c.border = border;
  });
  hr.height = 26;

  // 明细行
  r++;
  const first = r;
  let idx = 0;
  for (const x of rows) {
    idx++;
    const rr = ws.getRow(r);
    const vals = o.showQtyDetail
      ? [idx, x.id || '', x.name, x.caliber, x.payQty, x.refQty, x.doneQty, x.baseQty, x.price, x.share, x.payable]
      : [idx, x.id || '', x.name, x.caliber, x.baseQty, x.price, x.share, x.payable];
    vals.forEach((v, i) => {
      const c = rr.getCell(i + 1);
      c.value = v;
      c.border = border;
      c.font = { size: 10 };
      if (i === 0) c.alignment = C.center;
      else if (i >= 4) c.alignment = R.right;
    });
    rr.getCell(PRICE_COL).numFmt = money;
    rr.getCell(SHARE_COL).numFmt = '0%';
    rr.getCell(AMT_COL).numFmt = money;
    rr.getCell(AMT_COL).font = { size: 10, bold: true };
    r++;
  }
  const lastRow = r - 1;
  const A = (i) => String.fromCharCode(64 + i);

  // 合计行
  const totQty = rows.reduce((s, x) => s + x.baseQty, 0);   // 一律按「应结算件数」口径合计，与金额一致
  const totAmt = r2(rows.reduce((s, x) => s + x.payable, 0));
  const tr = ws.getRow(r);
  ws.mergeCells(`A${r}:${A(QTY_COL - 1)}${r}`);
  tr.getCell(1).value = `合　计（共 ${rows.length} 个商品 / ${totQty} 件）`;
  tr.getCell(1).alignment = R.right;
  tr.getCell(QTY_COL).value = totQty;
  tr.getCell(QTY_COL).alignment = R.right;
  tr.getCell(AMT_COL).value = { formula: `SUM(${A(AMT_COL)}${first}:${A(AMT_COL)}${lastRow})`, result: totAmt };
  tr.getCell(AMT_COL).numFmt = money;
  for (let c = 1; c <= H; c++) {
    const cc = tr.getCell(c);
    cc.border = border;
    cc.font = { bold: true, size: 10 };
    cc.fill = { type: 'pattern', pattern: 'solid', fgColor: { argb: 'FFF9FAFB' } };
  }
  r += 2;

  // 金额大写
  if (o.amountInWords) {
    ws.mergeCells(`A${r}:${lastCol}${r}`);
    const c = ws.getCell(`A${r}`);
    c.value = `本期应付金额（大写）：人民币 ${amountToChinese(totAmt)}`;
    c.font = { size: 11, bold: true };
    c.alignment = { vertical: 'middle' };
    r++;
  }

  // 结算与付款
  const opening = num(sup.openingBalance);
  const paid = num(sup.paidAmount);
  const closing = r2(opening + totAmt - paid);
  ws.mergeCells(`A${r}:${lastCol}${r}`);
  const c2 = ws.getCell(`A${r}`);
  c2.value = `结算与付款：期初未付 ¥${opening.toFixed(2)}　＋　本期应付 ¥${totAmt.toFixed(2)}　−　本期已付 ¥${paid.toFixed(2)}　＝　期末未付 ¥${closing.toFixed(2)}`;
  c2.font = { size: 11, bold: true, color: { argb: 'FF1E3A8A' } };
  c2.alignment = { vertical: 'middle' };
  ws.getRow(r).height = 22;
  r += 2;

  // 备注与约定
  ws.mergeCells(`A${r}:${lastCol}${r}`);
  const nt = ws.getCell(`A${r}`);
  nt.value = '备注与约定';
  nt.font = { size: 10, bold: true, color: { argb: 'FF1F2937' } };
  r++;
  const notes = [
    `1. 本单金额 = 应结算件数 × 结算价${rows.some((x) => x.share !== 1) ? ' × 分成比例' : ''}；应结算件数按「${sup.caliber || o.caliberDefault || '净完成件数'}」口径统计。`,
    '2. 请乙方在「对账截止」前完成核对并签章回传；如有异议请在下方备注栏写明，双方另行协商。',
    '3. 结算价为双方约定的含税/不含税单价（以合同为准）；发票类型与税率按合同执行。',
    `4. 付款安排：账期「${sup.payTerm || '（待确认）'}」，付款金额以本单「期末未付」为准。`,
    '5. 双方确认本单所列数据为本次结算的最终依据，一式两份，甲乙双方各执一份。',
  ];
  if (o.footerNote) notes.push(`6. ${o.footerNote}`);
  notes.forEach((t) => {
    ws.mergeCells(`A${r}:${lastCol}${r}`);
    const c = ws.getCell(`A${r}`);
    c.value = t;
    c.font = { size: 9, color: { argb: 'FF4B5563' } };
    c.alignment = { vertical: 'top', wrapText: true };
    r++;
  });
  r++;

  // 异议备注栏
  ws.mergeCells(`A${r}:${lastCol}${r}`);
  ws.getCell(`A${r}`).value = '乙方异议 / 备注：';
  ws.getCell(`A${r}`).font = { size: 9, color: { argb: 'FF6B7280' } };
  ws.getRow(r).height = 34;
  r += 2;

  // 签章区
  if (o.signature) {
    ws.mergeCells(`A${r}:${A(Math.ceil(H / 2))}${r}`);
    ws.mergeCells(`${A(Math.ceil(H / 2) + 1)}${r}:${lastCol}${r}`);
    ws.getCell(`A${r}`).value = '甲方（采购方）确认（签字 / 盖章）：';
    ws.getCell(`${A(Math.ceil(H / 2) + 1)}${r}`).value = '乙方（供应商）确认（签字 / 盖章）：';
    for (const cc of [ws.getCell(`A${r}`), ws.getCell(`${A(Math.ceil(H / 2) + 1)}${r}`)]) cc.font = { size: 10 };
    r++;
    ws.mergeCells(`A${r}:${A(Math.ceil(H / 2))}${r}`);
    ws.mergeCells(`${A(Math.ceil(H / 2) + 1)}${r}:${lastCol}${r}`);
    ws.getCell(`A${r}`).value = '日期：　　　年　　月　　日';
    ws.getCell(`${A(Math.ceil(H / 2) + 1)}${r}`).value = '日期：　　　年　　月　　日';
    for (const cc of [ws.getCell(`A${r}`), ws.getCell(`${A(Math.ceil(H / 2) + 1)}${r}`)]) cc.font = { size: 10 };
    r += 2;
  }

  // 页脚声明
  ws.mergeCells(`A${r}:${lastCol}${r}`);
  const ft = ws.getCell(`A${r}`);
  ft.value = '本单据仅包含甲乙双方约定的供货结算信息，不包含任何平台经营数据。';
  ft.font = { size: 8, color: { argb: 'FF9CA3AF' } };
  ft.alignment = C.center;

  // 打印设置
  ws.pageSetup = { paperSize: 9, orientation: 'portrait', fitToPage: true, fitToWidth: 1, fitToHeight: 0, margins: { left: 0.5, right: 0.5, top: 0.6, bottom: 0.6, header: 0.2, footer: 0.2 } };
}

/**
 * 生成供应商结算单
 * @param {object} R calc.compute() 的结果对象
 * @returns {{enabled:boolean, dir:string, files:string[], skipped:string[], unmapped:number}}
 */
async function renderSupplierStatements(R, override = {}) {
  const { cfg, mi, rm, supplier } = R;
  const EJS = resolveModule('exceljs');
  const o = Object.assign(normalizeOpts(cfg), override);
  o.dir = path.resolve(cfg.outDir, o.dir);
  const caliberDefault = (cfg.productMap && cfg.productMap[0] && cfg.productMap[0].caliber) || '净完成件数';

  const out = { enabled: o.enabled, dir: o.dir, files: [], skipped: [], unmapped: supplier.unmapped.length };
  if (!o.enabled) return out;

  // 每家供应商的明细行（未映射商品没有供应商归属，天然不会进入任何单据）
  const targets = supplier.supAgg
    .map((s) => ({ s, rows: supplier.costRows.filter((r) => (r.supName && r.supName === s.name) || (s.code && r.supCode === s.code)) }))
    .filter((t) => t.rows.length || o.includeEmpty);
  const empty = supplier.supAgg.filter((s) => !supplier.costRows.some((r) => r.supName === s.name || (s.code && r.supCode === s.code)));

  fs.mkdirSync(o.dir, { recursive: true });
  const ctxBase = { o: Object.assign({}, o, { caliberDefault }), mi, rm, EJS };

  if (o.split) {
    for (const t of targets) {
      const wb = new EJS.Workbook();
      wb.creator = o.company.name || '电商核算技能';
      const ws = wb.addWorksheet(safeName(t.s.name).slice(0, 31) || '结算单');
      fillSheet(ws, Object.assign({ sup: t.s, rows: t.rows }, ctxBase));
      const fn = `结算单-${safeName(t.s.name)}-${mi.cn}.xlsx`;
      const fp = path.join(o.dir, fn);
      await wb.xlsx.writeFile(fp);
      out.files.push(fp);
    }
  } else {
    const wb = new EJS.Workbook();
    wb.creator = o.company.name || '电商核算技能';
    for (const t of targets) {
      const ws = wb.addWorksheet(safeName(t.s.name).slice(0, 31) || '结算单');
      fillSheet(ws, Object.assign({ sup: t.s, rows: t.rows }, ctxBase));
    }
    const fp = path.join(o.dir, `供应商结算单-${mi.cn}.xlsx`);
    if (targets.length) { await wb.xlsx.writeFile(fp); out.files.push(fp); }
  }

  out.skipped = empty.map((s) => s.name);
  return out;
}

module.exports = { renderSupplierStatements, amountToChinese, nextMonthDay, normalizeOpts };

/* 允许单独运行：node scripts/engine/statement.js --config ./pnl.config.json */
if (require.main === module) {
  (async () => {
    const { loadConfig } = require('../lib');
    const calc = require('./calc');
    const cfg = loadConfig();
    const res = await renderSupplierStatements(calc.compute(cfg));
    console.log(`\n[供应商结算单] ${res.dir}`);
    for (const f of res.files) console.log('  · ' + path.basename(f));
    if (res.skipped.length) console.log('  （本期无结算、已跳过：' + res.skipped.join('、') + '）');
    if (res.unmapped) console.log(`  ⚠ ${res.unmapped} 个商品未映射供应商/结算价，未进入任何结算单`);
    console.log('\n[done] statement');
  })().catch((e) => { console.error('[fatal]', e.message); process.exit(1); });
}
