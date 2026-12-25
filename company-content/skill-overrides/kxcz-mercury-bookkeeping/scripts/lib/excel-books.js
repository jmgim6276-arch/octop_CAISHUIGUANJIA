import { ExcelJS } from './runtime-deps.js';

const CURRENCY_FORMAT = '#,##0.00;(#,##0.00);"-"';
const MONTH_NAMES = Array.from({length: 12}, (_, i) => (i + 1) + "月");

// Translate display labels only. Preserve account names, user data and calculation keys.
const LABELS = new Map(Object.entries({
  "Revenue": "营业收入",
  "Sales/Service Revenue": "销售与服务收入",
  "Other Income": "其他收入",
  "Cost of Goods Sold": "营业成本",
  "Operating Expenses": "营业费用",
  "Net Income": "净利润",
  "Owner Draws/Distributions": "业主提款及分配",
  "Owner Contributions": "业主投入",
  "Owner Draws": "业主提款",
  "Rent": "租金",
  "Software": "软件费用",
  "Utilities": "水电费",
  "Payroll": "工资薪酬",
  "Bank Fees": "银行手续费",
  "Travel": "差旅费",
  "Meals": "餐费",
  "Office Supplies": "办公用品",
  "Professional Services": "专业服务费",
  "Insurance": "保险费",
  "Uncategorized": "未分类",
  "Other Expenses": "其他费用",
  "Taxes": "税费",
  "Sales": "销售收入",
  "Marketing": "营销费用",
  "Advertising": "广告费",
  "Interest Income": "利息收入",
  "Revenue Received": "收到的营业收入",
  "Expenses Paid": "支付的费用",
  "Operating Activities": "经营活动",
  "Financing Activities": "筹资活动"
}));
const display = value => LABELS.get(value) ?? value;

function fmt(amount) { return Number((amount || 0).toFixed(2)); }
function monthLabel(monthKey) { const [,m] = monthKey.split("-"); return MONTH_NAMES[parseInt(m,10)-1] || monthKey; }

function applyHeaderStyle(row) { row.font = { bold: true, size: 11 }; row.alignment = { horizontal: "left" }; }
function applySectionTotalStyle(row, colCount) {
  row.font = { bold: true, size: 11 };
  for (let i = 2; i <= colCount; i++) row.getCell(i).border = { top: { style: "thin" } };
}
function applyGrandTotalStyle(row, colCount) {
  row.font = { bold: true, size: 12 };
  for (let i = 2; i <= colCount; i++) row.getCell(i).border = { top: { style: "thin" }, bottom: { style: "double" } };
}
function setCurrencyFormat(row, startCol, endCol) {
  for (let i = startCol; i <= endCol; i++) row.getCell(i).numFmt = CURRENCY_FORMAT;
}

function buildPnlSheet(workbook, pnl) {
  const ws = workbook.addWorksheet("利润表");
  const hasMulti = pnl.months.length > 1;
  const dataCols = hasMulti ? pnl.months.length + 1 : 1;
  const totalCols = 1 + dataCols;

  ws.getColumn(1).width = 30;
  for (let i = 2; i <= totalCols; i++) ws.getColumn(i).width = 15;

  const titleRow = ws.addRow([pnl.entityName]); titleRow.font = { bold: true, size: 14 };
  const subRow = ws.addRow(["利润表"]); subRow.font = { size: 12 };
  const dateRow = ws.addRow([`${pnl.dateStart} 至 ${pnl.dateEnd}`]); dateRow.font = { size: 10, color: { argb: "FF666666" } };
  ws.addRow([]);

  if (hasMulti) {
    const headerRow = ws.addRow(["", ...pnl.months.map(monthLabel), "合计"]);
    applyHeaderStyle(headerRow);
    for (let i = 2; i <= totalCols; i++) headerRow.getCell(i).alignment = { horizontal: "right" };
  } else {
    const headerRow = ws.addRow(["", "金额"]);
    applyHeaderStyle(headerRow);
    headerRow.getCell(2).alignment = { horizontal: "right" };
  }

  function addCategoryRows(section) {
    const hdr = ws.addRow([display(section.name)]); hdr.font = { bold: true, size: 11 };
    ws.addRow([]);
    for (const cat of section.categories) {
      if (hasMulti) {
        const vals = pnl.months.map(m => fmt(cat.monthly[m]));
        const row = ws.addRow([`  ${display(cat.name)}`, ...vals, fmt(cat.total)]);
        setCurrencyFormat(row, 2, totalCols);
      } else {
        const row = ws.addRow([`  ${display(cat.name)}`, fmt(cat.total)]);
        setCurrencyFormat(row, 2, 2);
      }
    }
    const totalLabel = `${display(section.name)}合计`;
    if (hasMulti) {
      const monthTotals = pnl.months.map(m => fmt(section.categories.reduce((s,c) => s + (c.monthly[m]||0), 0)));
      const row = ws.addRow([totalLabel, ...monthTotals, fmt(section.sectionTotal)]);
      setCurrencyFormat(row, 2, totalCols); applySectionTotalStyle(row, totalCols);
    } else {
      const row = ws.addRow([totalLabel, fmt(section.sectionTotal)]);
      setCurrencyFormat(row, 2, 2); applySectionTotalStyle(row, 2);
    }
    ws.addRow([]);
  }

  const rev = pnl.sections.find(s => s.name === "Revenue");
  const cogs = pnl.sections.find(s => s.name === "Cost of Goods Sold");
  const opex = pnl.sections.find(s => s.name === "Operating Expenses");
  if (rev) addCategoryRows(rev);
  if (cogs) addCategoryRows(cogs);

  // Gross Profit
  if (hasMulti) {
    const gp = pnl.months.map(m => {
      const r = rev?.categories.reduce((s,c) => s + (c.monthly[m]||0), 0) || 0;
      const c = cogs?.categories.reduce((s,c2) => s + (c2.monthly[m]||0), 0) || 0;
      return fmt(r - c);
    });
    const gpRow = ws.addRow(["毛利", ...gp, fmt(pnl.summary.grossProfit)]);
    setCurrencyFormat(gpRow, 2, totalCols); applySectionTotalStyle(gpRow, totalCols);
  } else {
    const gpRow = ws.addRow(["毛利", fmt(pnl.summary.grossProfit)]);
    setCurrencyFormat(gpRow, 2, 2); applySectionTotalStyle(gpRow, 2);
  }
  ws.addRow([]);
  if (opex) addCategoryRows(opex);

  // Net Income
  if (hasMulti) {
    const ni = pnl.months.map(m => {
      const r = rev?.categories.reduce((s,c) => s + (c.monthly[m]||0), 0) || 0;
      const c = cogs?.categories.reduce((s,c2) => s + (c2.monthly[m]||0), 0) || 0;
      const o = opex?.categories.reduce((s,c3) => s + (c3.monthly[m]||0), 0) || 0;
      return fmt(r - c - o);
    });
    const niRow = ws.addRow(["净利润", ...ni, fmt(pnl.summary.netIncome)]);
    setCurrencyFormat(niRow, 2, totalCols); applyGrandTotalStyle(niRow, totalCols);
  } else {
    const niRow = ws.addRow(["净利润", fmt(pnl.summary.netIncome)]);
    setCurrencyFormat(niRow, 2, 2); applyGrandTotalStyle(niRow, 2);
  }
}

function buildBalanceSheetSheet(workbook, bs) {
  const ws = workbook.addWorksheet("资产负债表");
  ws.getColumn(1).width = 30; ws.getColumn(2).width = 18;
  ws.addRow(["资产负债表（收付实现制）"]).font = { bold: true, size: 14 };
  ws.addRow([`截至 ${bs.asOfDate}`]).font = { size: 10, color: { argb: "FF666666" } };
  ws.addRow([]);
  ws.addRow(["资产"]).font = { bold: true, size: 12 };
  ws.addRow([]);
  ws.addRow(["现金及现金等价物"]).font = { bold: true, size: 11 };
  for (const acct of bs.assets.cash.accounts) {
    const row = ws.addRow([`  ${acct.name}`, fmt(acct.balance)]); setCurrencyFormat(row, 2, 2);
  }
  const ta = ws.addRow(["资产合计", fmt(bs.assets.cash.total)]); setCurrencyFormat(ta, 2, 2); applySectionTotalStyle(ta, 2);
  ws.addRow([]); ws.addRow([]);
  ws.addRow(["所有者权益"]).font = { bold: true, size: 12 }; ws.addRow([]);
  let r = ws.addRow(["期初余额", fmt(bs.equity.beginningBalance)]); setCurrencyFormat(r, 2, 2);
  r = ws.addRow(["净利润", fmt(bs.equity.netIncome)]); setCurrencyFormat(r, 2, 2);
  if (bs.equity.ownerDraws !== 0) { r = ws.addRow(["业主提款及分配", fmt(bs.equity.ownerDraws)]); setCurrencyFormat(r, 2, 2); }
  const te = ws.addRow(["所有者权益合计", fmt(bs.equity.endingBalance)]); setCurrencyFormat(te, 2, 2); applyGrandTotalStyle(te, 2);
}

function buildCashFlowSheet(workbook, cf) {
  const ws = workbook.addWorksheet("现金流量表");
  ws.getColumn(1).width = 30; ws.getColumn(2).width = 18;
  ws.addRow(["现金流量表"]).font = { bold: true, size: 14 };
  ws.addRow([`${cf.dateStart} 至 ${cf.dateEnd}`]).font = { size: 10, color: { argb: "FF666666" } };
  ws.addRow([]);
  ws.addRow(["经营活动"]).font = { bold: true, size: 12 }; ws.addRow([]);
  for (const item of cf.operating.items) { const r = ws.addRow([`  ${display(item.name)}`, fmt(item.amount)]); setCurrencyFormat(r, 2, 2); }
  const ot = ws.addRow(["经营活动产生的现金流量净额", fmt(cf.operating.total)]); setCurrencyFormat(ot, 2, 2); applySectionTotalStyle(ot, 2);
  ws.addRow([]);
  if (cf.financing.items.length > 0) {
    ws.addRow(["筹资活动"]).font = { bold: true, size: 12 }; ws.addRow([]);
    for (const item of cf.financing.items) { const r = ws.addRow([`  ${display(item.name)}`, fmt(item.amount)]); setCurrencyFormat(r, 2, 2); }
    const ft = ws.addRow(["筹资活动产生的现金流量净额", fmt(cf.financing.total)]); setCurrencyFormat(ft, 2, 2); applySectionTotalStyle(ft, 2);
    ws.addRow([]);
  }
  const nc = ws.addRow(["现金净增加额", fmt(cf.netChange)]); setCurrencyFormat(nc, 2, 2); applySectionTotalStyle(nc, 2);
  ws.addRow([]);
  let r = ws.addRow(["期初现金余额", fmt(cf.beginningCash)]); setCurrencyFormat(r, 2, 2);
  r = ws.addRow(["期末现金余额", fmt(cf.endingCash)]); setCurrencyFormat(r, 2, 2); applyGrandTotalStyle(r, 2);
}

function buildTransactionDetailSheet(workbook, transactions) {
  const ws = workbook.addWorksheet("交易明细");
  ws.columns = [
    { header: "日期", key: "date", width: 12 },
    { header: "交易对方", key: "counterparty", width: 25 },
    { header: "摘要", key: "description", width: 30 },
    { header: "金额", key: "amount", width: 14 },
    { header: "分类", key: "category", width: 22 },
    { header: "置信度", key: "confidence", width: 12 },
  ];
  ws.getRow(1).font = { bold: true };
  for (const tx of transactions) {
    const row = ws.addRow({
      date: tx.date || tx.posted_at || "",
      counterparty: tx.counterparty || tx.counterparty_name || "",
      description: tx.description || tx.bank_description || "",
      amount: fmt(tx.amount),
      category: display(tx.category) || "未分类",
      confidence: tx.confidence != null ? Number((tx.confidence * 100).toFixed(0)) + "%" : "",
    });
    row.getCell("amount").numFmt = CURRENCY_FORMAT;
  }
  ws.autoFilter = { from: { row: 1, column: 1 }, to: { row: 1, column: 6 } };
  ws.views = [{ state: "frozen", ySplit: 1 }];
}

export async function generateBooksExcel(pnl, balanceSheet, cashFlow, transactions) {
  const workbook = new ExcelJS.Workbook();
  workbook.creator = "财税管家";
  workbook.created = new Date();
  buildPnlSheet(workbook, pnl);
  buildBalanceSheetSheet(workbook, balanceSheet);
  buildCashFlowSheet(workbook, cashFlow);
  buildTransactionDetailSheet(workbook, transactions);
  return workbook.xlsx.writeBuffer();
}
