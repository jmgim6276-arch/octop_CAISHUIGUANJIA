#!/usr/bin/env node
/**
 * 多单位自动开票虾 —— 多主体（多单位）蓝字发票开具编排器
 *
 * 与「自动开虾 2.0」的差别，只有一句话：
 *   2.0 解决"把票开出来"，本技能解决"在几家单位之间不出错地把票开出来"。
 *
 * 多单位场景特有的三个风险，本技能逐一设闸：
 *  1. 主体记错 —— 用单位档案（简称→全称+税号）代替人工记忆，税号从档案来，不手抄。
 *  2. 串户开票 —— 登录态可能停在上次那家公司，切户失败时页面看起来往往也像成功。
 *                所以开票前强制比对：档案税号 === 当前登录企业税号，不一致直接拦。
 *  3. 重复开票 —— 批量场景最容易把同一张开两次。开完写账本，再开同样的票直接拦。
 *
 * 设计原则
 *  - 不复制被依赖技能的任何代码，只调它们的命令行。它们单独升级，本技能自动跟上。
 *  - 不可逆动作（手机扫码、人脸识别、点「发票开具」）永远由人完成。
 *    批量不做成"一个进程连开 N 张"——那样刷脸二维码会被 buffer 住，人看不到。
 *    本技能只出计划、给断点，实际逐张调用，每张的二维码都能交到人手里。
 *
 * 退出码
 *   0 成功
 *   1 用法错误 / 意外异常
 *   2 单位关键词命中多家，需更精确
 *   3 调试浏览器没开，需先启动（会打印启动指令）
 *   4 需要扫码（已生成二维码，返回 qrPath）
 *   5 安全闸拦截（主体不符 / 参数非法 / 疑似重复开票 / 缺二次确认）
 *   6 链路执行失败（切换或开票中途报错）
 */

import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

const SKILLS_ROOT = process.env.ETAX_SKILLS_ROOT
  ? path.resolve(process.env.ETAX_SKILLS_ROOT)
  : path.resolve(__dirname, '..', '..');

const P = {
  login: path.join(SKILLS_ROOT, 'kxcz-jiangsu-etax-login', 'scripts', 'etax-login.mjs'),
  switch: path.join(SKILLS_ROOT, 'kxcz-jiangsu-etax-switch', 'scripts', 'etax-switch.mjs'),
  invoiceDir: path.join(SKILLS_ROOT, 'kxcz-jiangsu-invoice'),
  invoice: path.join(SKILLS_ROOT, 'kxcz-jiangsu-invoice', 'scripts', 'complete_invoice_face_auth.js'),
};

const PORT = Number(process.env.ETAX_CDP_PORT || 9333);
const CDP = `http://127.0.0.1:${PORT}`;
const LOGINB = 'https://etax.jiangsu.chinatax.gov.cn:8443/loginb/';
const NODE = process.execPath;

/* 浏览器与 profile 位置：全部按当前机器探测，不写死用户名 */
const EDGE_CANDIDATES = [
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
  process.env.LOCALAPPDATA
    ? path.join(process.env.LOCALAPPDATA, 'Microsoft', 'Edge', 'Application', 'msedge.exe')
    : '',
];

function findEdge() {
  for (const c of EDGE_CANDIDATES) {
    if (c && fs.existsSync(c)) return c;
  }
  return null;
}

/** Windows 路径 → Git Bash 风格，便于直接粘进 Bash 运行 */
function toBashPath(p) {
  const abs = path.resolve(p).replace(/\\/g, '/');
  const m = abs.match(/^([A-Za-z]):(.*)$/);
  return m ? `/${m[1].toLowerCase()}${m[2]}` : abs;
}

function launchCommand() {
  const edge = findEdge();
  const profile = path.resolve(process.env.KXCZ_ETAX_PROFILE || '.kxcz/etax/edge-profile');
  const exe = edge ? edge : '/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
  return `"${exe}" --remote-debugging-port=${PORT} --remote-debugging-address=127.0.0.1 --user-data-dir="${profile}" --no-first-run --no-default-browser-check "https://etax.jiangsu.chinatax.gov.cn/"`;
}

const DATA_DIR = path.resolve(process.env.KXCZ_ETAX_DATA || '.kxcz/etax');
const UNITS_FILE = process.env.DUOKAIPIAO_UNITS
  ? path.resolve(process.env.DUOKAIPIAO_UNITS)
  : path.join(DATA_DIR, 'etax-units.json');
const LEDGER_FILE = process.env.DUOKAIPIAO_LEDGER
  ? path.resolve(process.env.DUOKAIPIAO_LEDGER)
  : path.join(DATA_DIR, 'etax-ledger.jsonl');

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const norm = (s) => String(s || '').replace(/\s+/g, '');
const out = (o) => console.log(JSON.stringify(o, null, 2));

class Stop extends Error {
  constructor(code, payload) {
    super(payload.summary || 'stopped');
    this.code = code;
    this.payload = payload;
  }
}
const stop = (code, payload) => { throw new Stop(code, payload); };

/* ------------------------------------------------------------------ */
/* 基础工具                                                            */
/* ------------------------------------------------------------------ */

function run(args, { stream = false, cwd = P.invoiceDir, env = {} } = {}) {
  return new Promise((resolve) => {
    let child;
    try {
      child = spawn(NODE, args, {
        cwd,
        windowsHide: true,
        env: { ...process.env, ...env },
      });
    } catch (e) {
      return resolve({ code: -1, out: '', err: 'spawn failed: ' + e.message });
    }
    const o = [];
    const e = [];
    child.stdout.on('data', (d) => { o.push(d); if (stream) process.stdout.write(d); });
    child.stderr.on('data', (d) => { e.push(d); if (stream) process.stderr.write(d); });
    child.on('error', (err) => resolve({ code: -1, out: '', err: String(err) }));
    child.on('close', (code) => resolve({
      code,
      out: Buffer.concat(o).toString('utf8'),
      err: Buffer.concat(e).toString('utf8'),
    }));
  });
}

function parseJson(text) {
  if (!text) return null;
  const s = text.indexOf('{');
  const e = text.lastIndexOf('}');
  if (s < 0 || e <= s) return null;
  try { return JSON.parse(text.slice(s, e + 1)); } catch { return null; }
}

async function httpJson(p, method = 'GET') {
  const res = await fetch(CDP + p, { method, signal: AbortSignal.timeout(5000) });
  const txt = await res.text();
  try { return JSON.parse(txt); } catch { return txt; }
}

async function portAlive() {
  try {
    const v = await httpJson('/json/version');
    return !!(v && v.webSocketDebuggerUrl);
  } catch { return false; }
}

const TAX_RE = /(etax\.jiangsu|dppt\.|chinatax)/i;

async function listTabs() {
  const list = await httpJson('/json/list');
  return Array.isArray(list) ? list.filter((t) => t.type === 'page') : [];
}

async function loginStatus() {
  const r = await run([P.login, 'status']);
  const j = parseJson(r.out);
  if (!j) return { ok: false, loggedIn: false, raw: (r.out || r.err || '').slice(0, 400) };
  return j;
}

/* ------------------------------------------------------------------ */
/* 单位档案：简称 → 全称 + 税号                                          */
/* ------------------------------------------------------------------ */

const USCC_RE = /^[0-9A-Z]{18}$/;

const SEED_UNITS = { note: '请导入用户授权管理的单位档案；初始无企业。', units: [] };

function ensureUnitsFile() {
  if (fs.existsSync(UNITS_FILE)) return false;
  fs.mkdirSync(path.dirname(UNITS_FILE), { recursive: true });
  fs.writeFileSync(UNITS_FILE, JSON.stringify(SEED_UNITS, null, 2), 'utf8');
  return true;
}

function loadUnits() {
  const seeded = ensureUnitsFile();
  let raw;
  try {
    raw = JSON.parse(fs.readFileSync(UNITS_FILE, 'utf8'));
  } catch (e) {
    stop(1, { summary: '单位档案不是合法 JSON：' + UNITS_FILE, detail: e.message });
  }
  const units = Array.isArray(raw) ? raw : (Array.isArray(raw.units) ? raw.units : []);
  const clean = units
    .filter((u) => u && (u.alias || u.name))
    .map((u) => ({
      alias: String(u.alias || u.name || '').trim(),
      name: String(u.name || '').trim(),
      uscc: String(u.uscc || '').toUpperCase().trim(),
      keyword: String(u.keyword || u.alias || u.name || '').trim(),
      grade: u.grade ? String(u.grade) : null,
      note: u.note ? String(u.note) : null,
    }));
  return { units: clean, seeded, file: UNITS_FILE };
}

/** 按别名 / 全称 / 税号定位唯一单位 */
function resolveUnit(ref) {
  const { units, seeded } = loadUnits();
  const key = norm(ref).toUpperCase();
  if (!key) stop(1, { summary: '单位标识为空' });

  let hits = units.filter((u) => norm(u.alias).toUpperCase() === key);
  if (!hits.length) hits = units.filter((u) => norm(u.uscc) === key);
  if (!hits.length) hits = units.filter((u) => norm(u.name).includes(norm(ref)));
  if (!hits.length) hits = units.filter((u) => norm(u.alias).includes(norm(ref)));

  if (hits.length === 1) {
    const u = hits[0];
    if (seeded) {
      return { ...u, _seeded: true, _unitsFile: UNITS_FILE };
    }
    return u;
  }
  if (hits.length > 1) {
    stop(2, {
      summary: `单位「${ref}」命中 ${hits.length} 家，请给更精确的简称或税号`,
      candidates: hits.map((u) => ({ alias: u.alias, name: u.name, uscc: u.uscc })),
      unitsFile: UNITS_FILE,
    });
  }
  stop(5, {
    summary: `单位档案里没有「${ref}」`,
    hint: '先登记：units import <file.json>，或用 units 查看现有档案与路径',
    unitsFile: UNITS_FILE,
    known: units.map((u) => ({ alias: u.alias, uscc: u.uscc })),
  });
}

/* ------------------------------------------------------------------ */
/* 开票账本：防重复开票                                                 */
/* ------------------------------------------------------------------ */

function ledgerAppend(rec) {
  try {
    fs.mkdirSync(path.dirname(LEDGER_FILE), { recursive: true });
    fs.appendFileSync(LEDGER_FILE, JSON.stringify({ at: new Date().toISOString(), ...rec }) + '\n', 'utf8');
  } catch { /* 账本写失败不应阻断已完成的业务 */ }
}

function ledgerRead(limit = 200) {
  if (!fs.existsSync(LEDGER_FILE)) return [];
  const lines = fs.readFileSync(LEDGER_FILE, 'utf8').split('\n').filter(Boolean);
  const recs = [];
  for (const l of lines.slice(-limit)) {
    try { recs.push(JSON.parse(l)); } catch { /* skip */ }
  }
  return recs;
}

const dupKey = (sellerUscc, buyerUscc, total) =>
  [String(sellerUscc).toUpperCase(), String(buyerUscc).toUpperCase(), Number(total).toFixed(2)].join('|');

function findDup(inv, v) {
  const key = dupKey(inv.sellerUscc, inv.buyerUscc, v.total);
  const recs = ledgerRead(500).filter((r) => r.status === 'ok' && r.dupKey === key);
  return recs.length ? recs[recs.length - 1] : null;
}

/* ------------------------------------------------------------------ */
/* 参数归一化与校验                                                     */
/* ------------------------------------------------------------------ */

/** 把 seller 别名展开成完整主体信息；档案税号优先，手写税号只能作为一致性校验 */
function normalizeInvoice(raw) {
  if (!raw || typeof raw !== 'object') stop(5, { summary: '参数不是对象' });
  const inv = { ...raw };

  const aliasRef = raw.seller || raw.unit || raw.sellerAlias;
  if (aliasRef) {
    const u = resolveUnit(aliasRef);
    if (inv.sellerUscc && String(inv.sellerUscc).toUpperCase() !== u.uscc) {
      stop(5, {
        summary: '参数里的 sellerUscc 与单位档案不一致，已拦截',
        unit: u.alias,
        archiveUscc: u.uscc,
        paramUscc: inv.sellerUscc,
        hint: '通常说明手抄税号有误。以档案为准，或先修正档案。',
      });
    }
    inv.sellerUscc = u.uscc;
    inv.sellerName = inv.sellerName || u.name;
    inv.issuerKeyword = inv.issuerKeyword || u.keyword || u.alias;
    inv._unit = u.alias;
    inv._unitName = u.name;
  } else if (!inv.sellerUscc && inv.sellerName) {
    // 只给了全称：尝试用档案补税号
    try {
      const u = resolveUnit(inv.sellerName);
      inv.sellerUscc = u.uscc;
      inv.sellerName = inv.sellerName || u.name;
      inv.issuerKeyword = inv.issuerKeyword || u.keyword || u.alias;
      inv._unit = u.alias;
      inv._unitName = u.name;
    } catch { /* 档案里没有，交给 validate 报错 */ }
  }
  return inv;
}

function validateParams(p) {
  const errors = [];
  const warns = [];

  if (!p || typeof p !== 'object') return { errors: ['参数文件不是对象'], warns, items: [], total: 0 };

  if (!USCC_RE.test(String(p.sellerUscc || '').toUpperCase())) {
    errors.push('开票主体税号缺失或不是 18 位（用 seller 指定单位简称可自动补齐）');
  }
  if (!p.buyerName || String(p.buyerName).trim().length < 2) errors.push('buyerName 缺失或过短（企业全称一般不少于 2 字）');
  if (!USCC_RE.test(String(p.buyerUscc || '').toUpperCase())) {
    errors.push('buyerUscc 缺失或不是 18 位统一社会信用代码');
  }
  if (p.sellerUscc && p.buyerUscc && String(p.sellerUscc).toUpperCase() === String(p.buyerUscc).toUpperCase()) {
    errors.push('购买方与销售方是同一税号，红冲/特殊情形请人工办理');
  }

  const t = String(p.ticketType || '');
  if (!/专票|专用|普通|普票/.test(t)) errors.push('ticketType 必须是「专票」或「普通发票」');

  const items = Array.isArray(p.items) ? p.items : [];
  if (!items.length) errors.push('items 为空，至少一行商品');

  let total = 0;
  items.forEach((it, i) => {
    const n = i + 1;
    if (!it || !it.name || !String(it.name).trim()) errors.push(`第 ${n} 行缺 name`);
    let amt = 0;
    if (it && it.amount != null && it.amount !== '') {
      amt = Number(it.amount);
      if (!isFinite(amt) || amt <= 0) errors.push(`第 ${n} 行 amount 必须为正数`);
    } else if (it && it.qty != null && it.price != null) {
      const q = Number(it.qty), pr = Number(it.price);
      if (!isFinite(q) || q <= 0) errors.push(`第 ${n} 行 qty 必须为正数`);
      if (!isFinite(pr) || pr <= 0) errors.push(`第 ${n} 行 price 必须为正数`);
      amt = (q || 0) * (pr || 0);
    } else {
      errors.push(`第 ${n} 行需要 amount，或 qty + price`);
    }
    if (it && it.name && !/[\u4e00-\u9fa5]/.test(it.name)) {
      warns.push(`第 ${n} 行商品名称不含中文，确认税局税收分类编码能匹配`);
    }
    total += isFinite(amt) ? amt : 0;
  });

  return { errors, warns, items, total: Math.round(total * 100) / 100 };
}

function readJsonFile(file) {
  const abs = path.resolve(file);
  if (!fs.existsSync(abs)) stop(1, { summary: '文件不存在: ' + abs });
  try {
    return { abs, data: JSON.parse(fs.readFileSync(abs, 'utf8')) };
  } catch (e) {
    stop(1, { summary: '不是合法 JSON: ' + abs, detail: e.message });
  }
}

function preview(p, v) {
  return {
    seller: p._unit ? `${p._unit}（${p.sellerName}）` : p.sellerName || null,
    sellerUscc: p.sellerUscc,
    buyerName: p.buyerName,
    buyerUscc: p.buyerUscc,
    ticketType: p.ticketType,
    items: v.items.map((it) => ({
      name: it && it.name ? it.name : '(缺名称)',
      amount: it && it.amount != null && it.amount !== ''
        ? it.amount
        : (it && it.qty != null && it.price != null ? `${it.qty} x ${it.price}` : '(缺金额)'),
    })),
    total: v.total,
    warns: v.warns,
  };
}

/* ------------------------------------------------------------------ */
/* 标签页卫生                                                          */
/* ------------------------------------------------------------------ */

async function ensureWorkbench() {
  const before = await listTabs();
  const wb = before.find((t) => /\/loginb\//.test(t.url || ''));
  let keepId;
  let opened = false;

  if (wb) {
    keepId = wb.id;
  } else {
    const created = await httpJson('/json/new?' + encodeURIComponent(LOGINB), 'PUT');
    if (!created || !created.id) stop(6, { summary: '无法新建标签页，CDP /json/new 不可用' });
    keepId = created.id;
    opened = true;
  }

  const closed = [];
  for (const t of before) {
    if (t.id === keepId) continue;
    if (!TAX_RE.test(t.url || '')) continue;
    try { await httpJson('/json/close/' + t.id); closed.push((t.url || '').slice(0, 90)); } catch { /* ignore */ }
  }

  await sleep(opened ? 3500 : 800);
  return { opened, closed, keepId };
}

/* ------------------------------------------------------------------ */
/* prepare：推到"已登录 + 目标单位 + 工作台首页"                          */
/* ------------------------------------------------------------------ */

async function prepare(opts = {}) {
  const { unit, company, role, qrPath } = opts;
  const steps = [];

  // 单位档案优先：税号从档案取，切户关键词也从档案取
  let target = null;
  if (unit) {
    const u = resolveUnit(unit);
    target = { alias: u.alias, name: u.name, uscc: u.uscc, keyword: u.keyword || u.alias, seeded: !!u._seeded };
  }
  const companyKeyword = target ? target.keyword : company;

  if (!(await portAlive())) {
    stop(3, {
      summary: '调试浏览器没开，需要先启动',
      launch: launchCommand(),
      note: '以 Bash 后台任务方式启动后，重新执行 prepare',
    });
  }

  const tidy = await ensureWorkbench();
  steps.push({ step: 'tabs', ...tidy });

  let st = await loginStatus();
  if (!st.loggedIn || st.onLoginPage) {
    const qr = qrPath || path.join(os.tmpdir(), `duokaipiao-qr-${Date.now()}.png`);
    const r = await run([P.login, 'login', '--qr', qr]);
    const lj = parseJson(r.out);
    stop(4, {
      summary: '未登录，二维码已生成，等待扫码',
      qrPath: (lj && lj.qrPath) || qr,
      pageUrl: (lj && lj.pageUrl) || null,
      target: target ? { alias: target.alias, name: target.name, uscc: target.uscc } : null,
      steps,
      next: '把 qrPath 图片给用户扫（务必选「企业业务」），扫完重新执行同一条命令',
    });
  }
  steps.push({ step: 'login', loggedIn: true, company: st.company, uscc: st.uscc });

  // 已在目标单位就直接跳过，避免无谓切户触发风控
  const alreadyThere = target
    ? String(st.uscc || '').toUpperCase() === target.uscc
    : (companyKeyword ? norm(st.company).includes(norm(companyKeyword)) : true);

  if (!alreadyThere) {
    const kw = target ? target.keyword : companyKeyword;
    steps.push({ step: 'switch', from: st.company, to: target ? target.name : kw });

    let r = await run([P.switch, 'switch', kw, ...(role ? ['--role', role] : [])]);
    let j = parseJson(r.out);

    if (j && Array.isArray(j.candidates)) {
      stop(2, { summary: '关键词命中多家，请给更精确的名称', candidates: j.candidates, steps });
    }
    if (!j || j.ok !== true) {
      await sleep(2500);
      r = await run([P.switch, 'switch', kw, ...(role ? ['--role', role] : [])]);
      j = parseJson(r.out);
    }
    if (j && Array.isArray(j.candidates)) {
      stop(2, { summary: '关键词命中多家，请给更精确的名称', candidates: j.candidates, steps });
    }
    if (!j || j.ok !== true) {
      stop(6, {
        summary: '切换未成功',
        detail: (r.out || r.err || '').slice(-600),
        hint: '若提示需要重新认证，重扫后再执行，先 status 确认是否已在目标单位，不要盲目再切',
        steps,
      });
    }
    steps.push({ step: 'switch-done', company: j.company, uscc: j.uscc, role: j.role });
    st = await loginStatus();
  } else {
    steps.push({ step: 'switch', skipped: '已在目标单位' });
  }

  // 落点复核：以税号为准，不以名称相似度为准
  if (target && String(st.uscc || '').toUpperCase() !== target.uscc) {
    stop(5, {
      summary: '切换后落在的单位与目标税号不一致',
      want: { alias: target.alias, name: target.name, uscc: target.uscc },
      got: { company: st.company, uscc: st.uscc },
      hint: '不要在此状态下开票。先 status 确认，必要时重新扫码',
      steps,
    });
  }

  return {
    ok: true,
    unit: target ? target.alias : null,
    company: st.company || null,
    uscc: st.uscc || null,
    grade: st.grade || null,
    deadline: st.deadline || null,
    onWorkbench: /\/loginb\//.test(st.url || ''),
    url: st.url || null,
    seededUnits: target ? target.seeded : false,
    steps,
  };
}

/* ------------------------------------------------------------------ */
/* 开票                                                                */
/* ------------------------------------------------------------------ */

async function bill(file, confirm, { dryRun = false, allowDup = false, index = null } = {}) {
  let raw;
  if (index != null) {
    const { data } = readJsonFile(file);
    const list = Array.isArray(data) ? data : (data.invoices || data.items || []);
    if (!Array.isArray(list) || !list.length) stop(1, { summary: '批次文件里没有 invoices 数组' });
    if (index < 1 || index > list.length) stop(1, { summary: `index 超出范围：1~${list.length}` });
    raw = list[index - 1];
  } else {
    raw = readJsonFile(file).data;
  }

  const inv = normalizeInvoice(raw);
  const v = validateParams(inv);

  if (v.errors.length) {
    stop(5, { summary: '参数校验未通过，未做任何操作', errors: v.errors, warns: v.warns, preview: preview(inv, v) });
  }

  if (!dryRun) {
    stop(5, {
      summary: '当前公司版先提供开票检查与填表预览；税收分类和税率需本人在税局页面核对后手动开具',
      hint: '使用 bill <文件> --dry-run 填表预览；不能把未核对税率的原包自动开具流程用于客户发票',
      preview: preview(inv, v),
    });
  }

  // 闸一：疑似重复
  const dup = findDup(inv, v);
  if (dup && !allowDup) {
    stop(5, {
      summary: '账本里有同主体、同购买方、同金额的开票记录，疑似重复开票，已拦截',
      ledgerRecord: { at: dup.at, invoiceNo: dup.invoiceNo, seller: dup.sellerName, buyer: dup.buyerName, total: dup.total },
      hint: '确认确实要再开一张（如分批交付），加 --allow-dup 明确放行',
      preview: preview(inv, v),
    });
  }

  // 闸二：二次确认
  if (!dryRun && !confirm) {
    stop(5, {
      summary: '缺少二次确认，未做任何操作',
      hint: '加 --confirm <购买方税号>，必须与参数里的 buyerUscc 完全一致',
      preview: preview(inv, v),
    });
  }
  if (!dryRun && String(confirm).toUpperCase() !== String(inv.buyerUscc).toUpperCase()) {
    stop(5, {
      summary: '二次确认的税号与参数不一致，已拦截',
      confirm,
      buyerUscc: inv.buyerUscc,
      hint: '税号对不上说明有一处抄错了，这正是这道闸要拦的情况',
    });
  }

  // 闸三：主体必须是当前登录企业
  const prep = await prepare({ unit: inv._unit || null, company: inv._unit ? null : (inv.issuerKeyword || null) });
  if (String(prep.uscc || '').toUpperCase() !== String(inv.sellerUscc).toUpperCase()) {
    stop(5, {
      summary: '当前登录企业不是本张票的开票主体，已拦截',
      expect: { uscc: inv.sellerUscc, name: inv.sellerName || null },
      current: { uscc: prep.uscc, company: prep.company },
      hint: '换到正确的单位再开，或检查参数里的 seller / sellerUscc',
    });
  }
  if (!prep.onWorkbench) {
    stop(5, { summary: '当前页面不在工作台首页，开票脚本要求从首页点进去', url: prep.url });
  }

  const itemsFile = path.join(os.tmpdir(), `duokaipiao-items-${Date.now()}.json`);
  fs.writeFileSync(itemsFile, JSON.stringify(v.items, null, 2), 'utf8');

  const ticketType = /专票|专用/.test(String(inv.ticketType)) ? '专票' : '普通发票';

  console.log(dryRun
    ? '\n=== 干跑：填完表单即停，不会开出任何发票 ==='
    : '\n=== 即将开票（参数已过校验、防重、主体三闸）===');
  console.log(`  开票主体：${prep.company}  ${prep.uscc}`);
  console.log(`  购买方  ：${inv.buyerName}  ${inv.buyerUscc}`);
  console.log(`  票种    ：${ticketType}`);
  console.log(`  商品行  ：${v.items.length} 行，合计 ${v.total.toFixed(2)} 元`);
  console.log('=========================================\n');

  const r = await run(
    [P.invoice, inv.buyerName, inv.buyerUscc, ticketType, itemsFile],
    { stream: true, env: { KXCZ_EXPECT_SELLER: inv.sellerUscc, KXCZ_EXPECT_BUYER: inv.buyerUscc, KAIPIAO2_STOP_BEFORE_SUBMIT: dryRun ? '1' : '0' } },
  );

  const text = (r.out || '') + '\n' + (r.err || '');

  if (/DRYRUN_STOP/.test(text)) {
    return {
      ok: true,
      dryRun: true,
      shot: (text.match(/DRYRUN_SHOT=(.+)/) || [])[1]?.trim() || null,
      seller: { unit: inv._unit || null, company: prep.company, uscc: prep.uscc },
      buyer: { name: inv.buyerName, uscc: inv.buyerUscc },
      ticketType,
      items: v.items.length,
      total: v.total,
      note: '表单已填完但未提交，未产生发票，未写账本。',
    };
  }

  const qr = (text.match(/QR_PATH=(.+)/) || [])[1];
  const invoiceNo = (text.match(/发票号码[:：]\s*([^\s，,]+)/) || [])[1];
  const pdf = (text.match(/PDF路径[:：]\s*(.+)/) || [])[1];
  const failed = r.code !== 0 || (/错误[:：]/.test(text) && !invoiceNo);

  if (failed) {
    ledgerAppend({
      status: 'failed',
      unit: inv._unit || null, sellerName: prep.company, sellerUscc: prep.uscc,
      buyerName: inv.buyerName, buyerUscc: inv.buyerUscc,
      ticketType, total: v.total, invoiceNo: null,
      detail: text.split('\n').filter((l) => /错误|⚠️|❌|超时/.test(l)).slice(-6).join(' / ').slice(0, 400),
    });
    stop(6, {
      summary: '开票链路中途失败',
      invoiceNo: null,
      qrPath: qr ? qr.trim() : null,
      detail: text.split('\n').filter((l) => /错误|⚠️|❌|等待|超时/.test(l)).slice(-12),
      hint: '看开票脚本目录下的 error.png 定位卡在哪一步',
    });
  }

  if (invoiceNo) {
    ledgerAppend({
      status: 'ok',
      unit: inv._unit || null,
      sellerName: prep.company, sellerUscc: prep.uscc,
      buyerName: inv.buyerName, buyerUscc: inv.buyerUscc,
      ticketType, total: v.total, invoiceNo,
      pdf: pdf ? pdf.trim() : null,
      dupKey: dupKey(prep.uscc, inv.buyerUscc, v.total),
    });
  }

  return {
    ok: !!invoiceNo,
    status: invoiceNo ? 'issued' : 'awaiting_verification',
    invoiceNo: invoiceNo || null,
    pdf: pdf ? pdf.trim() : null,
    qrPath: qr ? qr.trim() : null,
    seller: { unit: inv._unit || null, company: prep.company, uscc: prep.uscc },
    buyer: { name: inv.buyerName, uscc: inv.buyerUscc },
    ticketType,
    items: v.items.length,
    total: v.total,
    ledger: invoiceNo ? LEDGER_FILE : null,
    note: invoiceNo ? null : '未从输出里抓到发票号码，请人工核对是否已实际开出',
  };
}

/* ------------------------------------------------------------------ */
/* batch：只出计划，不执行                                              */
/* ------------------------------------------------------------------ */

async function batchPlan(file) {
  const { data } = readJsonFile(file);
  const list = Array.isArray(data) ? data : (data.invoices || data.items || []);
  if (!Array.isArray(list) || !list.length) stop(1, { summary: '批次文件里没有 invoices 数组' });

  const rows = [];
  const errors = [];
  const groups = new Map();

  list.forEach((raw, i) => {
    const idx = i + 1;
    let inv = null;
    let v = null;
    try {
      inv = normalizeInvoice(raw);
      v = validateParams(inv);
    } catch (e) {
      const payload = e instanceof Stop ? e.payload : { summary: e.message };
      errors.push({ index: idx, unit: raw && (raw.seller || raw.unit) || null, error: payload.summary, candidates: payload.candidates || null });
      return;
    }
    if (v.errors.length) {
      errors.push({ index: idx, unit: inv._unit || null, error: v.errors.join('；') });
      return;
    }
    const dup = findDup(inv, v);
    const row = {
      index: idx,
      unit: inv._unit || null,
      unitName: inv.sellerName || null,
      sellerUscc: inv.sellerUscc,
      buyerName: inv.buyerName,
      buyerUscc: inv.buyerUscc,
      ticketType: /专票|专用/.test(String(inv.ticketType)) ? '专票' : '普通发票',
      total: v.total,
      status: dup ? 'already_invoiced' : 'pending',
      ledgerInvoiceNo: dup ? dup.invoiceNo : null,
    };
    rows.push(row);

    const key = inv.sellerUscc;
    if (!groups.has(key)) {
      groups.set(key, { unit: inv._unit || null, unitName: inv.sellerName || null, uscc: inv.sellerUscc, count: 0, total: 0, indexes: [] });
    }
    const g = groups.get(key);
    g.count += 1;
    g.total = Math.round((g.total + v.total) * 100) / 100;
    g.indexes.push(idx);
  });

  const unitGroups = [...groups.values()];
  const totalAll = Math.round(rows.reduce((s, r) => s + r.total, 0) * 100) / 100;
  const pending = rows.filter((r) => r.status === 'pending');

  // 需要切户次数：按分组顺序执行，若当前登录单位正好是第一个分组则少切一次
  let currentUscc = null;
  if (await portAlive()) {
    try {
      const st = await loginStatus();
      if (st.loggedIn) currentUscc = String(st.uscc || '').toUpperCase() || null;
    } catch { /* ignore */ }
  }
  const switches = unitGroups.length === 0
    ? 0
    : unitGroups.length - (currentUscc && unitGroups[0].uscc === currentUscc ? 1 : 0);

  return {
    ok: errors.length === 0,
    mode: 'plan',
    units: unitGroups,
    invoices: rows,
    errors,
    summary: {
      count: list.length,
      valid: rows.length,
      pending: pending.length,
      alreadyInvoiced: rows.length - pending.length,
      total: totalAll,
      switches,
      currentUnitUscc: currentUscc,
    },
    next: errors.length
      ? '先修掉 errors，再重新出计划。有错时不要开任何一张。'
      : (pending.length
        ? `逐张执行：bill <批次文件> --index <序号> --confirm <该张购买方税号>。建议按 units 分组顺序来，同组内连续开完再切下一家，切户次数最少。`
        : '本批全部已在账本中，无需再开。'),
  };
}

/* ------------------------------------------------------------------ */
/* doctor / status / whoami                                            */
/* ------------------------------------------------------------------ */

async function doctor() {
  const checks = [];
  const add = (name, ok, detail) => checks.push({ name, ok, detail });

  for (const [k, p] of [['login 技能', P.login], ['switch 技能', P.switch], ['开票脚本', P.invoice]]) {
    add(k, fs.existsSync(p), p);
  }

  const dep = await run(['-e', "console.log(require.resolve('playwright-core'))"]);
  add('playwright-core', dep.code === 0, dep.code === 0 ? dep.out.trim() : '未装，开票会失败');

  const edge = findEdge();
  add('Edge 浏览器', !!edge, edge || '未找到，需手动改 EDGE_CANDIDATES');

  const profile = path.resolve(process.env.KXCZ_ETAX_PROFILE || '.kxcz/etax/edge-profile');
  add('调试 profile', true, profile);

  const alive = await portAlive();
  add('调试端口 ' + PORT, alive, alive ? '已开启' : '未开启（本地校验类命令仍可用）');

  const u = loadUnits();
  add('单位档案', u.units.length > 0, `${u.units.length} 家 · ${u.file}`);
  const bad = u.units.filter((x) => !USCC_RE.test(x.uscc));
  if (bad.length) add('档案税号格式', false, bad.map((x) => `${x.alias}:${x.uscc || '(空)'}`).join(', '));

  const led = ledgerRead(1000);
  add('开票账本', true, `${led.filter((r) => r.status === 'ok').length} 条成功记录 · ${LEDGER_FILE}`);

  let st = null;
  if (alive) {
    st = await loginStatus();
    add('登录态', !!st.loggedIn, st.loggedIn ? `${st.company} ${st.uscc || ''}` : '未登录，需扫码');
    if (st.loggedIn) {
      const hit = u.units.find((x) => x.uscc === String(st.uscc || '').toUpperCase());
      add('当前单位在档案中', !!hit, hit ? `${hit.alias}（${hit.name}）` : '未登记，建议 units import 补上');
    }
  }

  return {
    ok: checks.every((c) => c.ok),
    checks,
    unitsFile: u.file,
    ledgerFile: LEDGER_FILE,
    company: st?.company || null,
    uscc: st?.uscc || null,
  };
}

async function whoami() {
  if (!(await portAlive())) stop(3, { summary: '调试浏览器没开', state: 'no-browser' });
  const st = await loginStatus();
  const u = loadUnits();
  const hit = st.loggedIn
    ? u.units.find((x) => x.uscc === String(st.uscc || '').toUpperCase())
    : null;
  return {
    ok: true,
    loggedIn: !!st.loggedIn,
    unit: hit ? hit.alias : null,
    company: st.company || null,
    uscc: st.uscc || null,
    grade: st.grade || null,
    deadline: st.deadline || null,
    url: st.url || null,
    onWorkbench: /\/loginb\//.test(st.url || ''),
    inArchive: !!hit,
    next: st.loggedIn ? null : 'prepare --unit <简称> 生成二维码',
  };
}

/* ------------------------------------------------------------------ */
/* CLI                                                                 */
/* ------------------------------------------------------------------ */

function argValue(argv, flag) {
  const eq = argv.find((a) => a.startsWith(flag + '='));
  if (eq) return eq.slice(flag.length + 1);
  const i = argv.indexOf(flag);
  return i >= 0 ? argv[i + 1] : null;
}

function usage() {
  console.log(`多单位自动开票虾 —— 多主体开票编排

  会话
    doctor                              环境自检（依赖、单位档案、账本、登录态）
    whoami                              当前登录的是哪家单位、在不在档案里
    prepare --unit <简称> [--role <身份>]
                                        推到"已登录 + 目标单位 + 工作台首页"（幂等）

  单位档案
    units                               列出已登记单位
    units import <file.json>            合并导入单位档案（按 alias 覆盖）
    units path                          打印档案与账本的文件路径

  单张
    check <params.json>                 只校验，不碰浏览器
    bill  <params.json> --confirm <购买方税号> [--dry-run] [--allow-dup]

  多张
    batch <batch.json>                  只出计划：按单位分组、金额、需切户次数、断点
    bill  <batch.json> --index <n> --confirm <购买方税号>
                                        执行批次里的第 n 张

示例见 references/ 下的 *.example.json

退出码 0成功 1用法 2单位重名 3需启动浏览器 4需扫码 5安全闸拦截 6链路失败`);
}

async function main() {
  const argv = process.argv.slice(2);
  const cmd = argv[0];
  const rest = argv.slice(1);

  switch (cmd) {
    case 'doctor':
      return out(await doctor());

    case 'whoami':
      return out(await whoami());

    case 'units': {
      const sub = rest[0];
      if (sub === 'path') {
        return out({ unitsFile: UNITS_FILE, ledgerFile: LEDGER_FILE });
      }
      if (sub === 'import') {
        const f = rest.find((a) => /\.json$/i.test(a));
        if (!f) stop(1, { summary: '用法: units import <file.json>' });
        const { data } = readJsonFile(f);
        const incoming = Array.isArray(data) ? data : (data.units || []);
        const cur = loadUnits();
        const map = new Map(cur.units.map((u) => [u.alias, u]));
        let added = 0, updated = 0;
        for (const raw of incoming) {
          if (!raw || !(raw.alias || raw.name)) continue;
          const alias = String(raw.alias || raw.name).trim();
          const rec = {
            alias,
            name: String(raw.name || '').trim(),
            uscc: String(raw.uscc || '').toUpperCase().trim(),
            keyword: String(raw.keyword || raw.alias || raw.name || '').trim(),
            grade: raw.grade ? String(raw.grade) : null,
            note: raw.note ? String(raw.note) : null,
          };
          if (map.has(alias)) { map.set(alias, { ...map.get(alias), ...rec }); updated++; }
          else { map.set(alias, rec); added++; }
        }
        const next = { note: '由 units import 维护。税号错一位就会开错主体，改完请核对。', units: [...map.values()] };
        fs.mkdirSync(path.dirname(UNITS_FILE), { recursive: true });
        fs.writeFileSync(UNITS_FILE, JSON.stringify(next, null, 2), 'utf8');
        return out({ ok: true, added, updated, total: next.units.length, unitsFile: UNITS_FILE });
      }
      const u = loadUnits();
      return out({
        ok: true,
        unitsFile: u.file,
        ledgerFile: LEDGER_FILE,
        seeded: u.seeded,
        units: u.units.map((x) => ({
          alias: x.alias, name: x.name, uscc: x.uscc,
          keyword: x.keyword, grade: x.grade,
          usccOk: USCC_RE.test(x.uscc),
        })),
        note: u.seeded ? '这是首次自动生成的档案（税号取自实际登录会话），请核对后再用。' : null,
      });
    }

    case 'prepare': {
      const r = await prepare({
        unit: argValue(rest, '--unit'),
        company: argValue(rest, '--company'),
        role: argValue(rest, '--role'),
        qrPath: argValue(rest, '--qr'),
      });
      return out(r);
    }

    case 'check': {
      const f = rest.find((a) => /\.json$/i.test(a));
      if (!f) stop(1, { summary: '用法: check <params.json>' });
      const inv = normalizeInvoice(readJsonFile(f).data);
      const v = validateParams(inv);
      out({
        ok: v.errors.length === 0,
        errors: v.errors,
        warns: v.warns,
        preview: preview(inv, v),
        duplicate: (() => { const d = findDup(inv, v); return d ? { at: d.at, invoiceNo: d.invoiceNo } : null; })(),
        hint: v.errors.length ? '先修掉 errors' : '参数无误后执行 bill <params.json> --confirm <购买方税号>',
      });
      if (v.errors.length) process.exitCode = 5;
      return;
    }

    case 'bill': {
      const f = rest.find((a) => /\.json$/i.test(a)) || rest.find((a) => !a.startsWith('--'));
      const confirm = argValue(rest, '--confirm');
      const idxRaw = argValue(rest, '--index');
      const index = idxRaw != null ? Number(idxRaw) : null;
      const dryRun = rest.includes('--dry-run');
      const allowDup = rest.includes('--allow-dup');
      if (!f) stop(1, { summary: '用法: bill <params.json|batch.json> [--index n] --confirm <购买方税号> [--dry-run] [--allow-dup]' });
      if (idxRaw != null && (!Number.isInteger(index) || index < 1)) stop(1, { summary: '--index 必须是 ≥1 的整数' });
      return out(await bill(f, confirm, { dryRun, allowDup, index }));
    }

    case 'batch': {
      const f = rest.find((a) => /\.json$/i.test(a));
      if (!f) stop(1, { summary: '用法: batch <batch.json>' });
      const plan = await batchPlan(f);
      out(plan);
      // 有错时必须非 0：上层只能看退出码决定"能不能开下一张"
      if (!plan.ok) process.exitCode = 5;
      return;
    }

    case 'ledger': {
      const n = Number(argValue(rest, '--limit') || 20);
      const recs = ledgerRead(1000).slice(-n).reverse();
      return out({
        ok: true,
        ledgerFile: LEDGER_FILE,
        count: recs.length,
        records: recs.map((r) => ({
          at: r.at, status: r.status, unit: r.unit,
          seller: r.sellerName, buyer: r.buyerName,
          total: r.total, invoiceNo: r.invoiceNo, pdf: r.pdf || null,
        })),
      });
    }

    default:
      usage();
      process.exitCode = cmd ? 1 : 0;
  }
}

main().catch((e) => {
  if (e instanceof Stop) {
    out({ ok: false, ...e.payload });
    process.exit(e.code);
  }
  console.error('意外异常:', e.message);
  process.exit(1);
});
