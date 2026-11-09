#!/usr/bin/env node
/**
 * 增值税申报虾（一般）—— 江苏电子税务局「一般纳税人增值税及附加税费申报」编排器
 *
 * 解决的事：把"打开申报表 → 逐表核对 → 提交申报（含信息确认点选验证码）→ 确认申报成功"
 * 这一条链路做成可重复执行、每步可审计的动作，而不是靠人凭记忆点。
 *
 * 三条硬闸（任何情况不得绕过）
 *  1. 主体闸：--confirm 传的税号必须等于当前登录企业税号，不一致直接拦。
 *  2. 数据闸：进项税额必须等于本期已统计确认的税额（用 --input-tax 传入预期值比对）。
 *  3. 不可逆闸：提交申报前必须显式给 --confirm，且脚本会先把全部数字打印出来。
 *
 * 不负责：进项勾选、统计确认（用抵扣勾选流程）、税款缴纳、更正申报、财务报表报送。
 * 扫码登录与身份切换分别调用 skill.config.json 里配置的登录/切户技能，不复制其代码。
 *
 * 退出码
 *   0 成功
 *   1 用法错误 / 意外异常
 *   3 调试浏览器没开（会打印启动指令）
 *   4 未登录 / 需要重新扫码
 *   5 安全闸拦截（主体不符、数据不匹配、缺二次确认）
 *   6 流程失败（页面结构变化、等待超时等）
 *   7 信息确认验证码未通过（已给出字形切片，需视觉确认后带 --order 重试）
 */

import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { fileURLToPath } from 'node:url';
import {
  PORT,
  sleep,
  portAlive,
  browserInfo,
  listTabs,
  openTab,
  closeTab,
  findTab,
  Session,
  locatorJS,
} from './cdp.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

const SKILL_ROOT = path.resolve(__dirname, '..');
const CONFIG_PATH = path.join(SKILL_ROOT, 'skill.config.json');

const SKILLS_ROOT = process.env.ETAX_SKILLS_ROOT
  ? path.resolve(process.env.ETAX_SKILLS_ROOT)
  : path.resolve(SKILL_ROOT, '..');

/* ------------------------------------------------------------------ */
/* 配置：省份/站点/表名/端口全部集中到 skill.config.json，改配置不改代码 */
/* ------------------------------------------------------------------ */

const DEFAULT_CONFIG = {
  region: '江苏',
  loginUrl: 'https://etax.jiangsu.chinatax.gov.cn:8443/loginb/',
  hostPattern: 'jiangsu\\.chinatax\\.gov\\.cn',
  formNamePattern: '增值税及附加税费申报',
  declTabPattern: 'sbzx/view/lzsfjssb',
  resultTabPattern: 'submitResult',
  debugPort: 9333,
  menuPanelMaxX: 420,
  loginSkill: 'kxcz-jiangsu-etax-login',
  switchSkill: 'kxcz-jiangsu-etax-switch',
};

function loadConfig() {
  const cfg = { ...DEFAULT_CONFIG };
  let source = '内置默认值';
  if (fs.existsSync(CONFIG_PATH)) {
    try {
      const raw = JSON.parse(fs.readFileSync(CONFIG_PATH, 'utf8'));
      for (const k of Object.keys(DEFAULT_CONFIG)) {
        if (raw[k] !== undefined && raw[k] !== '' && raw[k] !== null) cfg[k] = raw[k];
      }
      source = CONFIG_PATH;
    } catch (e) {
      cfg.__error = '配置文件解析失败，已退回内置默认值：' + (e && e.message ? e.message : String(e));
    }
  } else {
    cfg.__error = '没找到 skill.config.json，已退回内置默认值（江苏）';
  }
  if (process.env.ETAX_LOGIN_URL) cfg.loginUrl = process.env.ETAX_LOGIN_URL;
  if (process.env.ETAX_REGION) cfg.region = process.env.ETAX_REGION;
  cfg.__source = source;
  return cfg;
}

const CFG = loadConfig();

const P = {
  login: path.join(SKILLS_ROOT, CFG.loginSkill, 'scripts', 'etax-login.mjs'),
  switch: path.join(SKILLS_ROOT, CFG.switchSkill, 'scripts', 'etax-switch.mjs'),
};

const NODE = process.execPath;
const LOGINB = CFG.loginUrl;

/* 配置里的正则必须"写错也不崩"：坏正则退回永不匹配的占位，
   由 config / 启动检查统一报错——否则用户改错一个字符就只看到一坨 SyntaxError。 */
const CONFIG_ERRORS = [];

function safeRe(pattern, label) {
  try {
    return new RegExp(pattern);
  } catch (e) {
    CONFIG_ERRORS.push(`${label} 不是合法正则：${pattern} → ${e && e.message ? e.message : e}`);
    return /(?!)/;
  }
}

const DECL_RE = safeRe(CFG.declTabPattern, 'declTabPattern');
const RESULT_RE = safeRe(CFG.resultTabPattern, 'resultTabPattern');
const HOST_RE = safeRe(CFG.hostPattern, 'hostPattern');
const FORM_RE = safeRe(CFG.formNamePattern, 'formNamePattern');
const MENU_MAX_X = Number(CFG.menuPanelMaxX) || 420;

/* ------------------------------------------------------------------ */
/* 通用                                                               */
/* ------------------------------------------------------------------ */

function stop(code, obj) {
  console.log(JSON.stringify({ ok: false, exitCode: code, ...obj }, null, 2));
  process.exit(code);
}

function ok(obj) {
  console.log(JSON.stringify({ ok: true, ...obj }, null, 2));
  process.exit(0);
}

function argValue(argv, flag, fallback = null) {
  const i = argv.indexOf(flag);
  if (i < 0) return fallback;
  return argv[i + 1] && !argv[i + 1].startsWith('--') ? argv[i + 1] : fallback;
}

function hasFlag(argv, flag) {
  return argv.includes(flag);
}

function findEdge() {
  const cands = [
    'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
    'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
    process.env.LOCALAPPDATA
      ? path.join(process.env.LOCALAPPDATA, 'Microsoft', 'Edge', 'Application', 'msedge.exe')
      : '',
  ];
  return cands.find((c) => c && fs.existsSync(c)) || null;
}

/** Windows 路径 → Git Bash 风格，便于直接粘进 Bash 运行 */
function toBashPath(p) {
  const abs = path.resolve(p).replace(/\\/g, '/');
  const m = abs.match(/^([A-Za-z]):(.*)$/);
  return m ? `/${m[1].toLowerCase()}${m[2]}` : abs;
}

function launchCommand() {
  const edge = findEdge();
  if (!edge) return null;
  const profile = path.resolve(process.env.KXCZ_ETAX_PROFILE || '.kxcz/etax/edge-profile');
  return `"${edge}" --remote-debugging-port=${PORT} --remote-debugging-address=127.0.0.1 --user-data-dir="${profile}" --no-first-run --no-default-browser-check "${LOGINB}"`;
}

function runScript(file, args) {
  const r = spawnSync(NODE, [file, ...args], { encoding: 'utf8', timeout: 120000 });
  const out = (r.stdout || '').trim();
  let json = null;
  if (out) {
    try {
      json = JSON.parse(out);
    } catch {
      const i = out.indexOf('{');
      if (i >= 0) {
        try {
          json = JSON.parse(out.slice(i));
        } catch {
          /* ignore */
        }
      }
    }
  }
  return { code: r.status, out, err: (r.stderr || '').trim(), json };
}

async function loginStatus() {
  if (!fs.existsSync(P.login)) {
    stop(1, { summary: '缺少依赖技能 ' + CFG.loginSkill, want: P.login, hint: '把两个依赖技能放到同一 skills 根目录，或用 ETAX_SKILLS_ROOT 指定根目录' });
  }
  const r = runScript(P.login, ['status']);
  if (!r.json) stop(6, { summary: '无法解析登录状态', detail: (r.out || r.err || '').slice(-400) });
  return r.json;
}

async function ensureBrowser() {
  if (await portAlive()) return;
  stop(3, {
    summary: '调试浏览器没开，需要先启动',
    launch: launchCommand(),
    note: '以 Bash 后台任务方式启动（run_in_background），再重新执行',
  });
}

/* ------------------------------------------------------------------ */
/* 数字解析                                                           */
/* ------------------------------------------------------------------ */

const NUM_RE = /(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}/;

/** 从 text 中 code 之后取第一个两位小数金额（自动跳过 0B05=0B02+0B03 这类公式） */
function pickNumber(text, code, window = 140) {
  const i = text.indexOf(code);
  if (i < 0) return null;
  const seg = text.slice(i + code.length, i + code.length + window);
  const m = seg.match(NUM_RE);
  return m ? Number(m[0].replace(/,/g, '')) : null;
}

/** 从 code 之后取 n 个金额 */
function pickNumbers(text, code, n = 2, window = 200) {
  const i = text.indexOf(code);
  if (i < 0) return [];
  const seg = text.slice(i + code.length, i + code.length + window);
  const all = seg.match(new RegExp(NUM_RE.source, 'g')) || [];
  return all.slice(0, n).map((s) => Number(s.replace(/,/g, '')));
}

function money(n) {
  return typeof n === 'number' && Number.isFinite(n) ? n.toFixed(2) : null;
}

/* ------------------------------------------------------------------ */
/* 页面：打开申报表                                                    */
/* ------------------------------------------------------------------ */

async function attachWorkbench() {
  let tab = await findTab(LOGINB);
  if (!tab) {
    const created = await openTab(LOGINB);
    if (!created || !created.id) stop(6, { summary: '无法新建工作台标签页' });
    tab = created;
    await sleep(3500);
  }
  const s = await Session.attach(tab);
  return s;
}

function fillButtonJS() {
  return `(() => {
    const formRe = new RegExp(${JSON.stringify(FORM_RE.source)});
    const rows = [...document.querySelectorAll('tr')].filter(tr => formRe.test(tr.innerText || ''));
    for (const tr of rows) {
      const btn = [...tr.querySelectorAll('button,a,span')].find(e => e.textContent.trim() === '填写申报表');
      if (btn) {
        const r = btn.getBoundingClientRect();
        if (r.width > 0) return JSON.stringify({ ok: true, x: Math.round(r.x + r.width/2), y: Math.round(r.y + r.height/2), row: tr.innerText.replace(/\\s+/g,' ').slice(0,90) });
      }
    }
    const any = [...document.querySelectorAll('button,a,span')].find(e => e.textContent.trim() === '填写申报表' && e.getBoundingClientRect().width > 0);
    if (any) {
      const r = any.getBoundingClientRect();
      return JSON.stringify({ ok: true, x: Math.round(r.x + r.width/2), y: Math.round(r.y + r.height/2), row: '未匹配到增值税行，取第一个' });
    }
    const todo = (document.body.innerText.match(/我的待办[\\s\\S]{0,300}/) || [''])[0].replace(/\\s+/g, ' ').slice(0, 300);
    return JSON.stringify({ ok: false, todo });
  })()`;
}

async function clickFillButton(s) {
  const js = fillButtonJS();
  return s.evalJson(js);
}

async function openDeclaration() {
  await ensureBrowser();
  const st = await loginStatus();
  if (!st.loggedIn) {
    stop(4, {
      summary: '未登录',
      hint: '先执行 ' + CFG.loginSkill + ' 登录（扫码选「企业业务」），或由本技能先执行 open 再扫码',
      company: st.company || null,
      url: st.url || null,
    });
  }

  const before = await listTabs();
  const oldDecl = before.filter((t) => DECL_RE.test(t.url || '') && !RESULT_RE.test(t.url || ''));

  const s = await attachWorkbench();
  await s.navigate(LOGINB);
  await sleep(2500);
  await s.waitFor(async () => /我的待办/.test(await s.text()), { what: '工作台加载', timeout: 25000 });

  const hit = await clickFillButton(s);
  if (!hit.ok) {
    stop(6, {
      summary: '工作台待办里没有可点击的「填写申报表」',
      company: st.company,
      todo: hit.todo,
      hint: '可能本期已申报（待办已清空）。确认是否需要更正申报',
    });
  }

  await s.click(hit.x, hit.y);

  let tab = null;
  const t0 = Date.now();
  while (Date.now() - t0 < 30000) {
    await sleep(1200);
    tab = await findTab(DECL_RE);
    if (tab && !RESULT_RE.test(tab.url || '')) break;
    tab = null;
  }
  if (!tab) stop(6, { summary: '点击「填写申报表」后没有出现申报页', row: hit.row });

  // 关掉历史遗留的申报页，避免后续抓错页面
  for (const t of oldDecl) {
    if (t.id !== tab.id) await closeTab(t.id);
  }

  ok({
    company: st.company,
    uscc: st.uscc,
    row: hit.row,
    url: tab.url,
    tabId: tab.id,
    next: '执行 read 读取各表数字（或用 --auto-biz 自动确认业务信息表）',
  });
}

async function attachDecl() {
  const tab = await findTab(DECL_RE);
  if (!tab) stop(6, { summary: '没有打开的申报页', hint: '先执行 open' });
  if (RESULT_RE.test(tab.url || '')) stop(6, { summary: '当前申报页已是「申报成功」结果页', hint: '执行 result 读取结果；如需再次申报请重新 open' });
  const s = await Session.attach(tab);
  return { s, tab };
}

/* ------------------------------------------------------------------ */
/* 页面：业务信息表                                                    */
/* ------------------------------------------------------------------ */

const BIZ_JS = `(() => {
  const txt = document.body.innerText.replace(/\\s+/g, ' ');
  // 必须真有"可见的"业务信息表弹窗；已确认过的表单可能残留在 DOM 里，不能只看文字
  const dialog = [...document.querySelectorAll('.t-dialog')].filter(e => e.getBoundingClientRect().width > 0)[0];
  if (!dialog || !/基本业务信息/.test((dialog.innerText || '') + txt)) {
    return JSON.stringify({ hasBiz: false, checked: [], btn: null });
  }
  const checked = [...dialog.querySelectorAll('.t-checkbox')].map(l => {
    const t = (l.innerText || '').trim();
    return t ? { text: t.slice(0, 20), on: l.classList.contains('t-is-checked') } : null;
  }).filter(Boolean);
  const btn = [...dialog.querySelectorAll('button')]
    .filter(b => b.getBoundingClientRect().width > 0)
    .find(b => b.textContent.trim() === '确定');
  let rect = null;
  if (btn) { const r = btn.getBoundingClientRect(); rect = { x: Math.round(r.x + r.width/2), y: Math.round(r.y + r.height/2) }; }
  return JSON.stringify({ hasBiz: true, checked, btn: rect });
})()`;

async function ensureBizConfirmed(s) {
  const info = await s.evalJson(BIZ_JS);
  if (!info.hasBiz || !info.btn) return { needed: false };
  await s.click(info.btn.x, info.btn.y);
  await sleep(3000);
  return { needed: true, checked: info.checked };
}

/* ------------------------------------------------------------------ */
/* 页面：逐表读取                                                      */
/* ------------------------------------------------------------------ */

const SHEETS = [
  // marker 必须只在右侧表格里出现；左侧目录也有同名文字，不能只靠它判断
  { key: 'cover', menu: '封面', marker: /纳税人识别号（统一社会信用代码）/ },
  { key: 'main', menu: '主表', marker: /0A00/ },
  { key: 's1', menu: '附列资料（一）', marker: /1A03/ },
  { key: 's2', menu: '附列资料（二）', marker: /2A00/ },
  { key: 's3', menu: '附列资料（三）', marker: /六税两费/ },
];

function menuClickJS(name) {
  return `(() => {
    const want = ${JSON.stringify(name)};
    const cands = [...document.querySelectorAll('div,span,li')]
      .filter(e => e.textContent.trim() === want && e.children.length <= 3);
    const hits = cands.map(e => ({ r: e.getBoundingClientRect() }))
      .filter(o => o.r.width > 0 && o.r.height > 0 && o.r.x < ${MENU_MAX_X});
    if (!hits.length) return JSON.stringify({ ok: false });
    const r = hits.sort((a, b) => b.r.width - a.r.width)[0].r;
    return JSON.stringify({ ok: true, x: Math.round(r.x + r.width/2), y: Math.round(r.y + r.height/2) });
  })()`;
}

async function clickMenu(s, name) {
  const js = menuClickJS(name);
  const hit = await s.evalJson(js);
  if (!hit.ok) throw new Error('左侧目录里找不到「' + name + '」');
  await s.click(hit.x, hit.y);
  await sleep(1200);
}

async function readAllSheets(s) {
  const out = {};
  let prev = await s.text();
  for (const sheet of SHEETS) {
    await clickMenu(s, sheet.menu);
    // 必须"文本变了 + 命中该表特征码"才算切换成功，防止左侧目录同名文字造成假通过
    const got = await s.waitFor(
      async () => {
        const t = await s.text();
        return t !== prev && sheet.marker.test(t) ? t : null;
      },
      { what: '打开「' + sheet.menu + '」', timeout: 20000 },
    );
    out[sheet.key] = got;
    prev = got;
  }
  return out;
}

function parseAll(texts) {
  const main = texts.main || '';
  const m = main.match(/税款所属期间[：: ]*(\d{4}-\d{2}-\d{2})\s*至\s*(\d{4}-\d{2}-\d{2})/);
  const period = m ? `${m[1]} 至 ${m[2]}` : null;

  const mainData = {
    sales: pickNumber(main, '0A00'),
    outputTax: pickNumber(main, '0B01'),
    inputTax: pickNumber(main, '0B02'),
    carryIn: pickNumber(main, '0B03'),
    inputTransferOut: pickNumber(main, '0B04'),
    deductibleTotal: pickNumber(main, '0B05'),
    actualDeduct: pickNumber(main, '0B06'),
    payableGeneral: pickNumber(main, '0B07'),
    carryOut: pickNumber(main, '0B08'),
    reduction: pickNumber(main, '0B11'),
    payableTotal: pickNumber(main, '0B20'),
    prepaidOffset: pickNumber(main, '0C01'),
    payableFinal: pickNumber(main, '0C02'),
    cityTax: pickNumber(main, '0D01'),
    eduSurcharge: pickNumber(main, '0D02'),
    localEdu: pickNumber(main, '0D03'),
  };

  const s2 = texts.s2 || '';
  const s2Total = pickNumbers(s2, '2A00', 2);
  const s2Special = pickNumbers(s2, '2A01', 2);

  const s1 = texts.s1 || '';
  const row1A03 = pickNumbers(s1, '1A03', 6);

  const parsedOk =
    mainData.sales !== null && mainData.outputTax !== null && mainData.payableTotal !== null;

  return { period, main: mainData, s1: { row1A03 }, s2: { total: s2Total, special: s2Special }, parsedOk };
}

async function collect() {
  const st = await loginStatus();
  const { s, tab } = await attachDecl();
  await s.waitFor(async () => /增值税及附加税费申报表/.test(await s.text()), {
    what: '申报表加载',
    timeout: 25000,
  });
  const biz = await ensureBizConfirmed(s);
  const texts = await readAllSheets(s);
  const numbers = parseAll(texts);
  s.close();
  return { st, tab, biz, texts, numbers };
}

async function cmdRead(argv) {
  const autoBiz = hasFlag(argv, '--auto-biz');
  await ensureBrowser();
  const st = await loginStatus();
  if (!st.loggedIn) stop(4, { summary: '未登录', hint: '先登录（扫码选「企业业务」）' });

  const { s } = await attachDecl();
  await s.waitFor(async () => /增值税及附加税费申报表/.test(await s.text()), { what: '申报表加载', timeout: 25000 });

  const biz = await ensureBizConfirmed(s);
  const texts = await readAllSheets(s);
  const numbers = parseAll(texts);

  if (hasFlag(argv, '--dump')) {
    const dir = argValue(argv, '--dump-dir', path.join(os.tmpdir(), 'vat-declare-' + Date.now()));
    fs.mkdirSync(dir, { recursive: true });
    for (const [k, v] of Object.entries(texts)) fs.writeFileSync(path.join(dir, k + '.txt'), v);
    await s.shot(path.join(dir, 'main.png'));
  }

  s.close();

  if (!numbers.parsedOk) {
    stop(6, {
      summary: '主表数字没解析出来，页面结构可能变了',
      company: st.company,
      uscc: st.uscc,
      bizConfirmed: biz.needed,
      mainTextHead: (texts.main || '').slice(0, 600),
      hint: '不要提交。先看 mainTextHead 判断页面形态，必要时人工读屏',
    });
  }

  ok({
    company: st.company,
    uscc: st.uscc,
    grade: st.grade || null,
    period: numbers.period,
    bizAutoConfirmed: biz.needed,
    bizOptions: biz.checked || null,
    main: numbers.main,
    s1: numbers.s1,
    s2: numbers.s2,
    sums: {
      note: '校验恒等式：应纳税额 = 销项 - 实际抵扣；实际抵扣 = min(应抵扣合计, 销项)',
      checkPayable: money((numbers.main.outputTax || 0) - (numbers.main.actualDeduct || 0)),
      checkDeductible: money((numbers.main.inputTax || 0) + (numbers.main.carryIn || 0) - (numbers.main.inputTransferOut || 0)),
    },
  });
}

async function cmdCheck(argv) {
  const expect = {
    sales: Number(argValue(argv, '--sales', 'NaN')),
    outputTax: Number(argValue(argv, '--output-tax', 'NaN')),
    inputTax: Number(argValue(argv, '--input-tax', 'NaN')),
    payable: Number(argValue(argv, '--payable', 'NaN')),
  };
  const { st, numbers } = await collect();
  const items = [];
  const expectPeriod = argValue(argv, '--period');
  if (expectPeriod) {
    items.push({
      key: '税款所属期',
      want: expectPeriod,
      got: numbers.period,
      pass: String(numbers.period || '').startsWith(expectPeriod),
    });
  }
  const push = (key, want, got) => {
    if (Number.isNaN(want)) return;
    items.push({ key, want: money(want), got: money(got), pass: Math.abs((want || 0) - (got || 0)) < 0.005 });
  };
  push('销售额', expect.sales, numbers.main.sales);
  push('销项税额', expect.outputTax, numbers.main.outputTax);
  push('进项税额', expect.inputTax, numbers.main.inputTax);
  push('应纳税额合计', expect.payable, numbers.main.payableTotal);

  const failed = items.filter((i) => !i.pass);
  if (failed.length) {
    stop(5, {
      summary: '申报表数字与预期不一致，不能提交',
      company: st.company,
      period: numbers.period,
      items,
      hint: '先查进项统计确认、销项未开票收入和所属期；修正差异后重新核对',
    });
  }
  ok({ company: st.company, period: numbers.period, items, main: numbers.main });
}

/* ------------------------------------------------------------------ */
/* 页面：信息确认验证码（极验文字点选）                                 */
/* ------------------------------------------------------------------ */

async function cmdSubmit(argv) {
  const confirm = argValue(argv, '--confirm');
  if (!confirm) {
    stop(5, {
      summary: '缺少 --confirm <统一社会信用代码>',
      hint: '提交申报不可撤销（只能更正），必须显式给出当前企业的税号作为二次确认',
    });
  }
  const expectPayable = Number(argValue(argv, '--payable', 'NaN'));
  const expectInput = Number(argValue(argv, '--input-tax', 'NaN'));
  const expectSales = Number(argValue(argv, '--sales', 'NaN'));
  const expectOutput = Number(argValue(argv, '--output-tax', 'NaN'));
  const expectPeriod = argValue(argv, '--period');

  if (hasFlag(argv, '--force')) stop(5, {summary:'公司版不允许 --force 跳过核对'});
  if (!/^[0-9A-Z]{18}$/i.test(confirm)) stop(5, {summary:'请提供完整的 18 位企业税号'});
  if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(expectPeriod || '')) stop(5, {summary:'必须提供税款所属期 --period YYYY-MM'});
  if (![expectSales, expectOutput, expectInput, expectPayable].every(Number.isFinite)) stop(5, {summary:'必须提供销售额、销项、进项和应纳税额的有限数值：--sales --output-tax --input-tax --payable'});

  await ensureBrowser();
  const st = await loginStatus();
  if (!st.loggedIn) stop(4, { summary: '未登录', hint: '先登录（扫码选「企业业务」）' });

  if (String(st.uscc || '').toUpperCase() !== String(confirm).toUpperCase()) {
    stop(5, {
      summary: '主体不符，拒绝提交',
      loggedIn: { company: st.company, uscc: st.uscc },
      confirm,
      hint: '先切到目标单位，复核右上角企业名称与税号后再提交',
    });
  }

  const { s } = await attachDecl();
  await s.waitFor(async () => /增值税及附加税费申报表/.test(await s.text()), { what: '申报表加载', timeout: 25000 });
  await ensureBizConfirmed(s);
  const texts = await readAllSheets(s);
  const numbers = parseAll(texts);

  if (!numbers.parsedOk) {
    stop(6, { summary: '主表数字没解析出来，已中止', mainTextHead: (texts.main || '').slice(0, 500) });
  }

  const mismatch = [];
  const cmp = (key, want, got) => {
    if (got == null || !Number.isFinite(got) || Math.abs(want - got) > 0.005) mismatch.push({key, want: money(want), got});
  };
  if (expectPeriod && !String(numbers.period || '').startsWith(expectPeriod)) {
    mismatch.push({ key: '税款所属期', want: expectPeriod, got: numbers.period });
  }
  cmp('销售额', expectSales, numbers.main.sales);
  cmp('销项税额', expectOutput, numbers.main.outputTax);
  cmp('进项税额', expectInput, numbers.main.inputTax);
  cmp('应纳税额合计', expectPayable, numbers.main.payableTotal);

  if (mismatch.length) {
    stop(5, {
      summary: '提交前比对不一致，已中止',
      mismatch,
      main: numbers.main,
      hint: '核对原始资料与当前申报表，修正不一致后重新核对',
    });
  }

  // 定位提交按钮
  const btnJS = locatorJS('提交申报', { maxWidth: 200, maxX: 99999 });
  const btn = await s.evalJson(btnJS);
  if (!btn.ok) stop(6, { summary: '找不到「提交申报」按钮' });

  const aboutToSubmit = {
    company: st.company,
    uscc: st.uscc,
    period: numbers.period,
    main: numbers.main,
    s2Special: numbers.s2.special,
    overrideMismatch: mismatch.length ? mismatch : null,
  };

  await s.click(btn.x, btn.y);

  s.close();
  stop(7, {
    status: 'awaiting_user_confirmation',
    summary: '已打开提交确认流程，请本人在浏览器核对信息并手动完成验证；尚未确认申报成功',
    aboutToSubmit,
    next: '本人完成后运行 result 读取税务局回执，不自动点验证码或最终确认',
  });
}

/** 点「确定」并等待跳转到申报结果页 */
async function cmdResult() {
  const tab = await findTab(RESULT_RE);
  if (!tab) stop(6, { summary: '没有申报结果页', hint: '先 open + submit，或到"办税进度及结果查询"里找' });
  const s = await Session.attach(tab);
  const txt = await s.text();
  const payMatch = txt.match(/应补（退）税费合计[：: ]*([\d,]+\.\d{2})/);
  s.close();
  ok({
    url: tab.url,
    success: /申报成功/.test(txt),
    payableFinal: payMatch ? Number(payMatch[1].replace(/,/g, '')) : null,
    head: txt.slice(0, 240),
  });
}

async function cmdDoctor() {
  const checks = [];
  const add = (name, pass, detail) => checks.push({ name, pass, detail });

  add('node 版本 ≥ 18', Number(process.versions.node.split('.')[0]) >= 18, process.versions.node);
  add('配置文件 skill.config.json', !!CFG.__source && CFG.__source !== '内置默认值', CFG.__source + (CFG.__error ? ' / ' + CFG.__error : ''));
  add('配置里的正则合法', CONFIG_ERRORS.length === 0, CONFIG_ERRORS.length ? CONFIG_ERRORS : 'ok');
  add('适配地区', true, CFG.region + ' / ' + LOGINB);
  add('依赖技能 ' + CFG.loginSkill, fs.existsSync(P.login), P.login);
  add('依赖技能 ' + CFG.switchSkill, fs.existsSync(P.switch), P.switch);
  if (Number(CFG.debugPort) !== PORT) {
    add('调试端口一致性', false, `配置写的是 ${CFG.debugPort}，实际使用 ${PORT}；请改 skill.config.json 或设置 ETAX_CDP_PORT=${CFG.debugPort}`);
  }

  const alive = await portAlive();
  add('调试端口 ' + PORT, alive, alive ? 'ok' : launchCommand());
  if (alive) {
    const info = await browserInfo();
    add('浏览器', true, info && info.Browser ? info.Browser : 'unknown');
    const tabs = await listTabs();
    add('税务站点标签页', tabs.some((t) => HOST_RE.test(t.url || '')), tabs.map((t) => (t.url || '').slice(0, 70)));
  }

  if (fs.existsSync(P.login)) {
    const st = await loginStatus();
    add('已登录', !!st.loggedIn, st.loggedIn ? `${st.company} / ${st.uscc}` : st.url);
    if (st.loggedIn) add('纳税信用等级', true, st.grade || '未知');
  }

  const failed = checks.filter((c) => !c.pass);
  console.log(JSON.stringify({ ok: failed.length === 0, config: CFG.__source, region: CFG.region, checks, failed: failed.map((f) => f.name) }, null, 2));
  process.exit(failed.length === 0 ? 0 : 3);
}

/** 打印当前生效配置，并检查必填项是否合理（不碰浏览器） */
async function cmdConfig() {
  const required = ['region', 'loginUrl', 'hostPattern', 'formNamePattern', 'declTabPattern', 'resultTabPattern', 'loginSkill', 'switchSkill'];
  const rows = required.map((k) => ({ key: k, value: CFG[k], pass: typeof CFG[k] === 'string' && CFG[k].trim().length > 0 }));
  // 正则能编译才算有效
  for (const k of ['hostPattern', 'formNamePattern', 'declTabPattern', 'resultTabPattern']) {
    const r = rows.find((x) => x.key === k);
    try {
      new RegExp(String(CFG[k]));
    } catch (e) {
      r.pass = false;
      r.value = String(CFG[k]) + '  ← 正则无效：' + e.message;
    }
  }
  const failed = rows.filter((r) => !r.pass);
  const out = {
    ok: failed.length === 0 && CONFIG_ERRORS.length === 0,
    config: CFG.__source,
    error: CFG.__error || null,
    errors: CONFIG_ERRORS,
    skillsRoot: SKILLS_ROOT,
    resolved: { login: P.login, switch: P.switch, debugPort: PORT, menuPanelMaxX: MENU_MAX_X },
    rows,
    failed: failed.map((f) => f.key),
  };
  console.log(JSON.stringify(out, null, 2));
  process.exit(failed.length === 0 && CONFIG_ERRORS.length === 0 ? 0 : 1);
}

/* ------------------------------------------------------------------ */
/* 自检（不碰浏览器：用真实页面文本回归解析逻辑）                       */
/* ------------------------------------------------------------------ */

const SAMPLE_MAIN = `示例纳税人有限公司 返回 首页 增值税及附加税费申报 报表列表 增值税及附加税费申报 * 封面 封面 * 主表 增值税及附加税费申报表主表 * 附列资料（一） 本期销售情况明细表 * 附列资料（二） 本期进项情况明细表 * 附列资料（三） 附加税费情况表 本年累计查询 调整业务信息表 上传附送资料 重置 暂存 增值税及附加税费申报表主表 税款所属期间：2026-10-01 至 2026-10-31 金额单位：元（列至角分） 纳税人名称：示例纳税人有限公司 项 目 栏次 一般项目本期数 销售额 全部销售额 0A00 13,000.00 税款计算 销项税额 0B01 780.00 进项税额 0B02 43.33 上期留抵税额 0B03 48,503.87 进项税额转出 0B04 0.00 应抵扣税额合计 0B05=0B02+0B03-0B04 48,547.20 实际抵扣税额 0B06(如0B05<0B01,则为0B05，否则为0B01） 780.00 按一般计税方法计算的应纳税额 0B07=0B01-0B06 0.00 期末留抵税额 0B08=0B05-0B06 47,767.20 应纳税额减征额 0B11(如0B07-0B09+0B10>0，则0B11≤0B07-0B09+0B10；如0B07-0B09+0B10≤0，则0B11≤0) 0.00 应纳税额合计 0B20=0B07-0B09+0B10-0B11 0.00 税款缴纳 本期抵减预缴税额 0C01(0C01≤0B20) 0.00 本期应补（退）税额 0C02=0B20-0C01 0.00 附加税费 城市维护建设税本期应补（退）税额 0D01 0.00 教育费附加本期应补（退）费额 0D02 0.00 地方教育附加本期应补（退）费额 0D03 0.00`;

const SAMPLE_S2 = `增值税及附加税费申报表附列资料（二） （本期进项税额明细） 税款所属期间：2026-10-01 至 2026-10-31 一、进项税额 项目 栏次 金额 税额 本期申报抵扣进项税额合计 2A00=2A01至2A49之和 722.17 43.33 增值税专用发票 2A01 722.17 43.33 机动车销售统一发票 2A02 0.00 0.00 通行费电子普通发票 2A03 0.00 0.00`;

function cmdSelftest() {
  const t = { main: SAMPLE_MAIN, s2: SAMPLE_S2, s1: '6%税率 1A03 13,000.00 780.00 0.00 0.00', s3: '附加税费情况表' };
  const p = parseAll(t);
  const want = {
    period: '2026-10-01 至 2026-10-31',
    sales: 13000,
    outputTax: 780,
    inputTax: 43.33,
    carryIn: 48503.87,
    deductibleTotal: 48547.2,
    actualDeduct: 780,
    payableTotal: 0,
    carryOut: 47767.2,
    payableFinal: 0,
  };
  const rows = [];
  rows.push({ key: 'period', want: want.period, got: p.period, pass: p.period === want.period });
  for (const k of ['sales', 'outputTax', 'inputTax', 'carryIn', 'deductibleTotal', 'actualDeduct', 'payableTotal', 'carryOut', 'payableFinal']) {
    const got = p.main[k];
    rows.push({ key: k, want: money(want[k]), got: money(got), pass: Math.abs((want[k] || 0) - (got || 0)) < 0.005 });
  }
  rows.push({ key: 's2.special', want: '722.17/43.33', got: (p.s2.special || []).join('/'), pass: p.s2.special[0] === 722.17 && p.s2.special[1] === 43.33 });
  rows.push({ key: 's1.row1A03', want: '13000/780', got: (p.s1.row1A03 || []).slice(0, 2).join('/'), pass: p.s1.row1A03[0] === 13000 && p.s1.row1A03[1] === 780 });

  // 配置注入到浏览器端的脚本必须语法合法：换省份改 formNamePattern / menuPanelMaxX 后最容易在这里挂
  rows.push({ key: 'cfg.formNamePattern', want: '合法正则', got: FORM_RE.source, pass: !CONFIG_ERRORS.some((e) => e.startsWith('formNamePattern')) });
  for (const [k, src] of [
    ['js.fillButton', fillButtonJS()],
    ['js.menuClick', menuClickJS('主表')],
  ]) {
    let pass = true;
    let got = '可解析';
    try {
      new Function(src);
    } catch (e) {
      pass = false;
      got = e && e.message ? e.message : String(e);
    }
    rows.push({ key: k, want: '可解析', got, pass });
  }

  const failed = rows.filter((r) => !r.pass);
  console.log(JSON.stringify({ ok: failed.length === 0, parsedOk: p.parsedOk, rows, failed: failed.map((f) => f.key) }, null, 2));
  process.exit(failed.length === 0 && p.parsedOk ? 0 : 6);
}

function usage() {
  console.log(`增值税申报虾（一般） v1.1.0  —— 适配地区：${CFG.region}

用法: node vat-declare.mjs <命令> [参数]

命令
  doctor                                   环境自检（端口/登录/依赖技能/地区配置）
  config                                   打印当前生效配置（不碰浏览器）
  selftest                                 解析逻辑回归（不碰浏览器，改代码后先跑）
  open                                     从工作台待办打开增值税申报表
  read [--dump] [--dump-dir DIR]           读取主表与三张附列资料，输出结构化数字
  check --sales --output-tax --input-tax --payable [--period YYYY-MM]
                                           与预期比对，不一致直接拦（退出码 5）
  submit --confirm <统一社会信用代码> --period YYYY-MM --sales <元> --output-tax <元> --input-tax <元> --payable <元>
                                           打开提交确认流程，验证码及最终确认由本人完成
  captcha [--order 0,1,2,3] [--go]         公司版停用自动验证码操作，请本人手动完成
  result                                   读取申报结果页

退出码
  0 已完成当前命令 / 1 用法错误 / 3 浏览器没开 / 4 未登录
  5 核对拦截 / 6 流程失败 / 7 等待本人确认

例
  node vat-declare.mjs doctor
  node vat-declare.mjs open
  node vat-declare.mjs read --dump
  node vat-declare.mjs check --period 2026-10 --input-tax 0 --payable 0
  node vat-declare.mjs submit --confirm <你的18位税号> --period 2026-10 --input-tax 0 --payable 0

换省份 / 换端口：改 skill.config.json，不必改代码。
`);
}

async function main() {
  const argv = process.argv.slice(2);
  const cmd = argv[0];
  if (!cmd || cmd === 'help' || cmd === '--help' || cmd === '-h') {
    usage();
    process.exit(0);
  }
  // 配置写坏时，除了 config/selftest 这类纯诊断命令，一律先停下说清楚错在哪
  if (CONFIG_ERRORS.length && !['config', 'selftest'].includes(cmd)) {
    stop(1, {
      summary: 'skill.config.json 有配置错误，先修好再跑',
      errors: CONFIG_ERRORS,
      hint: '执行 config 查看全部字段当前值；配置里凡是"正则"字段，括号/反斜杠要成对',
    });
  }
  switch (cmd) {
    case 'doctor':
      return cmdDoctor();
    case 'config':
      return cmdConfig();
    case 'open':
      return openDeclaration();
    case 'read':
      return cmdRead(argv);
    case 'check':
      return cmdCheck(argv);
    case 'submit':
      return cmdSubmit(argv);
    case 'captcha':
      stop(5, {summary:'验证码与最终确认由本人在浏览器手动完成；使用 result 读取回执'});
      return;
    case 'result':
      return cmdResult();
    case 'selftest':
      return cmdSelftest();
    default:
      console.error('未知命令: ' + cmd);
      usage();
      process.exit(1);
  }
}

main().catch((e) => {
  stop(1, { summary: '意外异常', error: e && e.message ? e.message : String(e) });
});
