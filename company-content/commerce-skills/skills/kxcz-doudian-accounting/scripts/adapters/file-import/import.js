/**
 * 通用文件导入适配器：把任意电商平台导出的 Excel / CSV 转成标准模型
 *
 * 用法：
 *   node scripts/adapters/file-import/import.js --mapping taobao-orders --file "订单导出.xlsx" [--sheet 0]
 *   node scripts/adapters/file-import/import.js --mapping ./my-mapping.json --file "结算单.csv" --append
 *
 * 参数：
 *   --mapping <名称|路径>   mappings/ 下的模板名（可省 .json），或直接给映射文件绝对/相对路径
 *   --file    <路径>        平台导出的 Excel(.xlsx/.xlsm) 或 CSV
 *   --sheet   <序号|名称>   工作表（默认取映射里的 sheet，再默认为第 1 个）
 *   --header  <行号>       表头所在行（覆盖映射里的 headerRow）
 *   --set     k=v[,k=v]    覆盖映射里的 constants（如 --set status=已完成）
 *   --append               追加到已有 std_*.json（默认覆盖）
 *   --method   <文本>      写入元信息里的「采集方式」（接口直连时传，如「官方开放 API 直连」）
 *   --dry-run              只打印识别结果，不写文件
 *
 * 设计要点：
 *   - 映射的方向是「标准字段 → 候选列名数组」，取第一个存在的列，兼容各平台改列名。
 *   - 候选列名写成 "sum:列A+列B" 表示多列相加（如微信小店的商家实收 = 实付 + 补贴 + 运费）。
 *   - statusMap 把平台专属状态词归一成通用词（已完成/已关闭/…），否则退款判定会失准。
 *   - rowFilter 可按原始列筛掉不纳入的行（如微信小店只取「已结算/部分结算」的订单流水）。
 *   - kind=ads 时按行累加广告消耗，合成 std_ads.json（利润表的推广费行）。
 *   - 环境里同时有「下单时间」和「支付时间」时，两者都要映射，否则订单口径会算错。
 */
const fs = require('fs');
const path = require('path');
const { loadConfig, resolveModule, readJSON, writeJSON, tmp, num, r2, dt, ymOf, mergeBy, pctNum, fracPct } = require('../../lib');
const M = require('../../engine/model');

const MAP_DIR = path.join(__dirname, 'mappings');
const EJS = resolveModule('exceljs');

function arg(name, def = '') {
  const a = process.argv;
  for (let i = 2; i < a.length; i++) {
    if (a[i] === `--${name}`) return a[i + 1] == null ? true : a[i + 1];
    if (a[i].startsWith(`--${name}=`)) return a[i].slice(name.length + 3);
  }
  return def;
}

/* ---------------- CSV 解析（支持引号与逗号转义） ---------------- */
function parseCSV(text) {
  const rows = [];
  let row = [], cell = '', q = false;
  const s = text.replace(/^\uFEFF/, '');
  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    if (q) {
      if (c === '"') { if (s[i + 1] === '"') { cell += '"'; i++; } else q = false; }
      else cell += c;
    } else if (c === '"') q = true;
    else if (c === ',') { row.push(cell); cell = ''; }
    else if (c === '\n') { row.push(cell); rows.push(row); row = []; cell = ''; }
    else if (c === '\r') { /* skip */ }
    else cell += c;
  }
  if (cell !== '' || row.length) { row.push(cell); rows.push(row); }
  return rows;
}

/* ---------------- 读取表格为二维数组 ---------------- */
async function readTable(file, sheetSel, headerRow) {
  const ext = path.extname(file).toLowerCase();
  if (ext === '.csv' || ext === '.txt' || ext === '.tsv') {
    const raw = fs.readFileSync(file, 'utf8');
    const rows = (ext === '.tsv' ? raw.split(/\r?\n/).map((l) => l.split('\t')) : parseCSV(raw));
    return { rows, sheetName: '(csv)' };
  }
  const wb = new EJS.Workbook();
  await wb.xlsx.readFile(file);
  let ws;
  if (sheetSel == null || sheetSel === '') ws = wb.worksheets[0];
  else if (/^\d+$/.test(String(sheetSel))) ws = wb.worksheets[Number(sheetSel)] || wb.worksheets[0];
  else ws = wb.getWorksheet(String(sheetSel)) || wb.worksheets[0];
  const rows = [];
  ws.eachRow({ includeEmpty: false }, (row) => {
    const arr = [];
    row.eachCell({ includeEmpty: true }, (cell, col) => {
      let v = cell.value;
      if (v && typeof v === 'object') {
        if (v.result !== undefined) v = v.result;
        else if (v.text !== undefined) v = v.text;
        else if (v.richText) v = v.richText.map((x) => x.text).join('');
        else if (v instanceof Date) v = v.toISOString().slice(0, 19).replace('T', ' ');
        else v = String(v);
      }
      arr[col - 1] = v;
    });
    rows[row.number - 1] = arr;
  });
  return { rows, sheetName: ws.name };
}

/* ---------------- 映射解析 ---------------- */
function resolveMapping(mappingArg) {
  const cands = [];
  if (/[\\/]/.test(mappingArg) || mappingArg.endsWith('.json')) cands.push(mappingArg);
  cands.push(path.join(MAP_DIR, mappingArg));
  cands.push(path.join(MAP_DIR, mappingArg + '.json'));
  cands.push(path.join(process.cwd(), mappingArg));
  cands.push(path.join(process.cwd(), mappingArg + '.json'));
  for (const c of cands) if (fs.existsSync(c)) return { path: path.resolve(c), map: readJSON(c) };
  const avail = fs.existsSync(MAP_DIR) ? fs.readdirSync(MAP_DIR).filter((f) => f.endsWith('.json')).map((f) => f.replace(/\.json$/, '')) : [];
  throw new Error(`未找到映射文件 "${mappingArg}"。可用模板：${avail.join(', ')}\n或传入自己的映射文件路径。`);
}

/* ---------------- 字段取值 ---------------- */
const hasCol = (rowData, c) => rowData[c] !== undefined && rowData[c] !== null && String(rowData[c]).trim() !== '';

/**
 * 取值：候选列按顺序取第一个非空列。
 * 候选名写成 "sum:列A+列B+列C" 时，表示这几个列相加（任一列存在即生效）。
 * 用于平台把同一笔金额拆成多列的场景，例如微信小店的
 * 「商家实收 = 用户实付 + 平台补贴 + 达人补贴 + 补交运费」。
 */
function pickValue(rowData, candidates) {
  for (const c of (candidates || [])) {
    if (typeof c !== 'string') continue;
    if (c.startsWith('sum:')) {
      const cols = c.slice(4).split('+').map((x) => x.trim()).filter(Boolean);
      const hit = cols.filter((x) => hasCol(rowData, x));
      if (!hit.length) continue;
      return r2(hit.reduce((s, x) => s + num(rowData[x]), 0));
    }
    if (hasCol(rowData, c)) return rowData[c];
  }
  return '';
}

/** 行过滤：映射里 rowFilter = { field: '结算状态' | [...候选列], in: [...], exclude: [...] } */
function passFilter(raw, rf) {
  if (!rf) return true;
  const cols = Array.isArray(rf.field) ? rf.field : [rf.field];
  let v = '';
  for (const c of cols) { if (c && hasCol(raw, c)) { v = String(raw[c]).trim(); break; } }
  if (!v) return rf.keepEmpty !== false;          // 取不到值时默认保留，避免误杀
  if (rf.in && !rf.in.some((x) => v.includes(x))) return false;
  if (rf.exclude && rf.exclude.some((x) => v.includes(x))) return false;
  return true;
}

/** 按 kind 转标准模型 */
function toStandard(kind, raw, map, constants, amountDivisor) {
  const g = (k) => { const value=pickValue(raw,map[k]); return value === '' && Object.hasOwn(constants,k) ? constants[k] : value; };
  if (typeof g('orderId') === 'number' && !Number.isSafeInteger(g('orderId'))) throw new Error('订单号已超出数值精度，请从平台重新导出文本格式订单号');
  const amount = (k) => {
    const v = num(g(k));
    return amountDivisor && amountDivisor > 1 ? v / amountDivisor : v;
  };
  const statusMap = map.statusMap || {};
  const rawStatus = String(g('status') || '').trim();
  const status = statusMap[rawStatus] || rawStatus || constants.status || '';

  if (kind === 'ads') {
    // 广告消耗汇总文件：按行累加，最终合成 std_ads.json
    return { spend: amount('spend'), label: String(g('channel') || constants.label || '广告消耗') };
  }
  if (kind === 'orders') {
    return M.normalizeOrder({
      orderId: g('orderId'),
      createTime: g('createTime'),
      payTime: g('payTime'),
      status,
      statusDone: /已完成|交易成功|已收货|交易完成|已结算/.test(status) ? true : undefined,
      payAmount: amount('payAmount'),
      refundAmount: amount('refundAmount'),
      refundQty: g('refundQty') === '' ? null : num(g('refundQty')),
      productId: g('productId'),
      productName: g('productName') || constants.productName || '(未提供商品名)',
      skuName: g('skuName'),
      qty: num(g('qty')) || 1,
      channel: g('channel'),
      platform: map.platform || constants.platform || '',
    });
  }
  if (kind === 'settlements') {
    // 费率列：默认按「百分数」解析（0.6 或 "0.6%" → 0.6）；若导出列存的是小数比例，映射里设 percentAsFraction: true
    const rateConv = map.percentAsFraction ? fracPct : pctNum;
    // 注意：这里**不改动任何金额**。有的平台把「支出总额」放在手续费字段里
    // （微信小店的 expenseAmount = 技术服务费 + 其他费用 + 结算前退款），
    // 若在此处剔除退款，会连带把 netEarning 为空时的兜底重算（pay − platformFee）一起带偏，
    // 导致全额退款单的应结被算成正数。该口径差异改由 calc.js 处理，
    // 依据是本映射声明的 feeIncludesRefund（已写入 std_meta.json）。
    return M.normalizeSettlement({
      orderId: g('orderId'),
      orderTime: g('orderTime'),
      settleTime: g('settleTime'),
      productId: g('productId'),
      productName: g('productName') || constants.productName || '(未提供商品名)',
      channel: g('channel'),
      payAmount: amount('payAmount'),
      subsidyAmount: amount('subsidyAmount'),
      platformFee: amount('platformFee'),
      platformFeeRate: g('platformFeeRate') === '' ? '' : rateConv(g('platformFeeRate')),
      commission: amount('commission'),
      commissionRate: g('commissionRate') === '' ? '' : rateConv(g('commissionRate')),
      netEarning: g('netEarning') === '' ? '' : amount('netEarning'),
      refundAmount: amount('refundAmount'),
      mcn: g('mcn'),
    });
  }
  if (kind === 'fees') {
    const desc = String(g('remark') || g('category') || '').trim();
    return M.normalizeFee({
      time: g('time') || g('settleTime'),
      category: String(g('category') || desc.split(/[_\-—]/)[0] || '其他').trim(),
      remark: desc,
      direction: g('direction') || constants.direction || '',
      amount: Math.abs(amount('amount')),
      orderId: g('orderId'),
      account: g('account') || constants.account || '',
    });
  }
  throw new Error(`映射的 kind 非法："${kind}"，应为 orders / settlements / fees / ads`);
}

const KINDS = { orders: 'std_orders.json', settlements: 'std_settlements.json', fees: 'std_fees.json', ads: 'std_ads.json' };

(async () => {
  const mappingArg = arg('mapping');
  const fileArg = arg('file');
  if (!mappingArg || !fileArg) {
    console.log('用法：node import.js --mapping <模板名|路径> --file <导出文件> [--sheet 0] [--header 1] [--set k=v] [--append] [--dry-run]');
    console.log('可用模板：' + (fs.existsSync(MAP_DIR) ? fs.readdirSync(MAP_DIR).filter((f) => f.endsWith('.json')).map((f) => '  ' + f.replace(/\.json$/, '')).join('\n') : '(无)'));
    process.exit(2);
  }
  const cfg = loadConfig();
  const { path: mapPath, map } = resolveMapping(mappingArg);
  const kind = map.kind || 'orders';
  const file = path.resolve(fileArg);
  if (!fs.existsSync(file)) throw new Error(`文件不存在：${file}`);

  const headerRow = Number(arg('header', '') || map.headerRow || 1);
  const { rows, sheetName } = await readTable(file, arg('sheet', '') || map.sheet, headerRow);
  console.log(`[file] ${file}`);
  console.log(`[sheet] ${sheetName}  行数=${rows.length}  表头行=${headerRow}  映射=${path.basename(mapPath)}  kind=${kind}`);

  const headers = (rows[headerRow - 1] || []).map((h) => String(h == null ? '' : h).trim());
  const present = headers.filter(Boolean);
  console.log(`[headers] ${present.length} 列：${present.slice(0, 25).join(' | ')}${present.length > 25 ? ' …' : ''}`);

  // 必填字段检查：给出清晰报错，而不是静默导入一堆空值
  const REQUIRED = { orders: ['orderId', 'productName', 'payAmount', 'createTime', 'status', 'refundAmount'], settlements: ['orderId', 'settleTime', 'payAmount'], fees: ['amount','time','direction'], ads: ['spend'] };
  const missReq = (REQUIRED[kind] || []).filter((k) => !(map.fields || {})[k] || !(map.fields[k] || []).some((c) => headers.includes(c)));
  if (missReq.length) {
    console.error(`\n[error] 必填字段未匹配到列：${missReq.join(', ')}`);
    console.error('请打开映射文件，把这些字段的候选列名改成导出文件的真实列名（右边是实际表头）：');
    console.error('  ' + present.join(' | '));
    process.exit(3);
  }
  // 非必填字段的匹配情况提示
  const fieldStatus = Object.keys(map.fields || {}).map((k) => ({
    k, hit: (map.fields[k] || []).find((c) => headers.includes(c)) || '',
  }));
  const missed = fieldStatus.filter((x) => !x.hit);
  if (missed.length) console.log(`[warn] 未匹配字段（将取默认值）：${missed.map((x) => x.k).join(', ')}`);

  const constants = Object.assign({}, map.constants || {});
  const setArg = arg('set', '');
  if (setArg) for (const kv of String(setArg).split(',')) { const [k, ...r] = kv.split('='); if (k) constants[k.trim()] = r.join('=').trim(); }

  const out = [];
  let skipped = 0, filtered = 0;
  /**
   * 注意：toStandard 的第二个参数语义是「字段映射对象」，而 statusMap / percentAsFraction
   * 是写在映射文件**顶层**的（与 fields 平级）。早期版本直接把 map.fields 传进去，
   * 导致 statusMap 与 percentAsFraction 永远读不到（中文状态词的映射一直静默失效）。
   * 这里把顶层的这两个配置合并进去，两种写法都兼容。
   */
  const fieldMap = Object.assign({}, map.fields || {}, {
    statusMap: map.statusMap || (map.fields && map.fields.statusMap) || {},
    percentAsFraction: map.percentAsFraction != null ? map.percentAsFraction : (map.fields && map.fields.percentAsFraction),
    platform: map.platform || (map.fields && map.fields.platform),
    // 平台费用字段是否已含结算退款（微信小店 expenseAmount）—— 见 toStandard 的 settlements 分支
    feeIncludesRefund: map.feeIncludesRefund === true || (map.fields && map.fields.feeIncludesRefund === true),
  });
  for (let r = headerRow; r < rows.length; r++) {
    const arr = rows[r] || [];
    if (!arr.some((v) => v !== undefined && v !== null && String(v).trim() !== '')) { skipped++; continue; }
    const raw = {};
    headers.forEach((h, i) => { if (h) raw[h] = arr[i]; });
    if (kind !== 'ads' && !passFilter(raw, map.rowFilter)) { filtered++; continue; }
    for (const key of REQUIRED[kind] || []) {
      if (pickValue(raw,fieldMap[key]) === '' && !Object.hasOwn(constants,key)) throw new Error(`第 ${r+1} 行必填字段 ${key} 为空`);
    }
    out.push(toStandard(kind, raw, fieldMap, constants, Number(map.amountDivisor || 0)));
  }
  if (filtered) console.log(`[filter] 按映射的 rowFilter 过滤掉 ${filtered} 行（${JSON.stringify(map.rowFilter)}）`);

  // 广告消耗：按行累加后合成 std_ads.json（不做订单/费用式的去重合并）
  if (kind === 'ads') {
    const totalSpend = r2(out.reduce((s, x) => s + (x.spend || 0), 0));
    const label = (out[0] && out[0].label) || constants.label || '广告消耗';
    console.log(`\n[parse] 有效行 ${out.length}（跳过空行 ${skipped}）`);
    console.log(`[ads] ${label} 合计 ${totalSpend.toFixed(2)} 元`);
    if (arg('dry-run')) { console.log('[dry-run] 未写文件'); return; }
    writeJSON(tmp(cfg, 'std_ads.json'), {
      totalSpend, label,
      note: constants.note || `由文件导入：${path.basename(file)}（${out.length} 行合计）`,
      source: path.basename(file),
    });
    console.log(`[saved] ${tmp(cfg, 'std_ads.json')}`);
    const metaPath0 = tmp(cfg, 'std_meta.json');
    const meta0 = readJSON(metaPath0, {}) || {};
    meta0.adapter = meta0.adapter || 'file-import';
    meta0.platform = meta0.platform || map.label || map.platform || '';
    meta0.method = arg('method', '') || '平台导出文件导入';
    meta0.sources = [...(meta0.sources || []), `导入文件：${path.basename(file)}（${sheetName}，映射 ${path.basename(mapPath)}，kind ads，${out.length} 行，合计 ${totalSpend.toFixed(2)} 元）`];
    writeJSON(metaPath0, meta0);
    console.log('\n[done] file-import/import.js');
    return;
  }

  const target = tmp(cfg, KINDS[kind]);
  const prev = arg('append') ? (readJSON(target, []) || []) : [];
  const keyFn = kind === 'fees' ? (x) => `${x.time}|${x.category}|${x.orderId}|${x.amount}` : (x) => `${x.orderId}|${x.productId}|${x.settleTime || ''}`;
  // 单次导入**不做去重**：平台报了几行就是几行。
  // 费用流水里「同一时刻 + 同科目 + 同金额 + 无关联单号」的行是真实存在的多笔
  // （例如同一秒内的多笔提现、同一时刻的多笔运费险），按内容去重会造成漏计。
  // 只有 --append（多份文件拼接）时才按 key 合并，避免同一个文件被导两次。
  const merged = prev.length ? mergeBy([...prev, ...out], keyFn) : out;
  console.log(`\n[parse] 有效行 ${out.length}（跳过空行 ${skipped}）${prev.length ? `，合并已有 ${prev.length} 行` : ''} → 合计 ${merged.length} 行`);
  console.log('[sample]', JSON.stringify(out[0] || {}, null, 1));

  // 口径声明提示：平台费用字段里是否已含结算退款（决定利润表要不要避免重复扣款）
  if (kind === 'settlements' && map.feeIncludesRefund) {
    const refSum = r2(merged.reduce((s, x) => s + num(x.refundAmount), 0));
    console.log(`[caliber] 映射声明 feeIncludesRefund=true：本批「平台费用」字段里含结算退款 ${refSum.toFixed(2)} 元`
      + `（该字段是支出总额，不是纯手续费）。`);
    console.log('[caliber] 明细数据按接口原样保存；利润表会把这部分退款从「平台服务费」中剔除，'
      + '避免与收入侧的退款冲减重复扣一次。');
  }

  if (arg('dry-run')) { console.log('[dry-run] 未写文件'); return; }

  writeJSON(target, merged);
  console.log(`[saved] ${target}`);

  // 元信息
  const metaPath = tmp(cfg, 'std_meta.json');
  const meta = readJSON(metaPath, {}) || {};
  meta.adapter = meta.adapter || 'file-import';
  meta.platform = meta.platform || map.label || map.platform || '';
  meta.method = arg('method', '') || '平台导出文件导入';
  if (kind === 'settlements' && map.feeIncludesRefund) meta.feeIncludesRefund = true;
  meta.sources = [...(meta.sources || []), `导入文件：${path.basename(file)}（${sheetName}，映射 ${path.basename(mapPath)}，kind ${kind}，${out.length} 行）`];
  writeJSON(metaPath, meta);

  // 汇总预览
  if (kind === 'orders') {
    const byMonth = M.rollupOrdersByMonth(merged);
    console.log('\n[订单口径·按自然月]  单位：元');
    console.log('月份\t订单数\t支付单\t支付额\t完成单\t完成额\t退款单\t退款额');
    for (const m of Object.keys(byMonth).sort()) {
      const a = byMonth[m];
      console.log([m, a.orders, a.paidCnt, a.paidAmt, a.doneCnt, a.doneAmt, a.refundCnt, a.refundAmt].join('\t'));
    }
    if (cfg.reportMonth) {
      const prods = M.rollupProducts(merged, cfg.reportMonth);
      console.log(`\n[商品维度 · ${cfg.reportMonth}]`);
      for (const k of Object.keys(prods)) {
        const p = prods[k];
        console.log(`${p.name}\t支付${p.payQty}件/${p.payAmt.toFixed(2)}\t完成${p.doneQty}件/${p.doneAmt.toFixed(2)}\t退款${p.refQty}件/${p.refAmt.toFixed(2)}`);
      }
    }
  } else {
    const total = merged.reduce((s, x) => s + (x.payAmount || x.amount || 0), 0);
    console.log(`\n[合计] ${merged.length} 行，金额合计 ${total.toFixed(2)} 元`);
  }
  console.log('\n[done] file-import/import.js');
})().catch((e) => { console.error('[fatal]', e.message); process.exit(1); });
