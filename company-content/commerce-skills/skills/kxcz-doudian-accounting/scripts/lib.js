/**
 * 公共库（平台无关）：依赖解析、配置加载、适配器加载、浏览器启动、数据读写工具。
 *
 * 设计原则：本文件不出现任何具体平台的业务字段名，平台差异一律落在
 *   scripts/adapters/<name>/adapter.json
 * 里，由 loadAdapter() 统一读取。
 */
const fs = require('fs');
const os = require('os');
const path = require('path');

/* ------------------------------------------------------------------ *
 * 1. 依赖解析
 *    playwright-core / exceljs / xlsx 需安装到隔离的 node 工作区。
 *    解析顺序：Node 默认解析 → NODE_PATH → 托管工作区 → 脚本同级 → npm 全局
 * ------------------------------------------------------------------ */
function resolveModule(name) {
  try { return require(name); } catch (e) { /* 继续尝试 */ }
  const home = os.homedir();
  const cands = [];
  if (process.env.KXCZ_NODE_RUNTIME) cands.push(path.join(process.env.KXCZ_NODE_RUNTIME, 'node_modules', name));
  if (process.env.NODE_PATH) {
    for (const p of process.env.NODE_PATH.split(path.delimiter)) if (p) cands.push(path.join(p, name));
  }
  cands.push(path.join(home, '.kxcz', 'runtime', 'node_modules', name));
  cands.push(path.join(__dirname, '..', 'node_modules', name));
  cands.push(path.join(process.cwd(), 'node_modules', name));
  cands.push(path.join(home, 'AppData', 'Roaming', 'npm', 'node_modules', name));
  for (const c of cands) {
    try { return require(c); } catch (e) { /* 继续 */ }
  }
  throw new Error(
    `未找到依赖 "${name}"。请先安装到隔离工作区：\n` +
    `  cd "${path.join(home, '.kxcz', 'binaries', 'node', 'workspace')}" && <node> <npm-cli> install ${name}`
  );
}

/* ------------------------------------------------------------------ *
 * 2. 配置
 * ------------------------------------------------------------------ */
const DEFAULT_CONFIG = {
  // 数据来源平台适配器名（对应 scripts/adapters/<name>/），如 doudian / file-import
  adapter: 'doudian',
  // 平台展示名（用于标题与文件名），留空则取 adapter.json 的 label
  platformLabel: '',
  // 工作目录（标准模型中间数据）
  workDir: '.kxcz/commerce/work',
  // 适配器登录态文件（浏览器型适配器用；文件导入型可忽略）
  statePath: '.kxcz/commerce/browser-state.json',
  // 交付物输出目录
  outDir: 'outputs/抖店核算',
  // 店铺/公司名（仅用于标题）
  shopName: '',
  // 出表月份（利润表主期间），格式 YYYY-MM
  reportMonth: '',
  // 需要采集/纳入的月份区间
  months: [],
  // 供应商档案
  suppliers: [],
  // 商品×供应商映射（结算价来源）
  productMap: [],
  // 费用科目识别规则；留空则取 adapter.json 的 feeRules
  feeRules: [],
  // 主文件与备查文件命名（留空则自动按 reportMonth 生成）
  mainFileName: '',
  backupFileName: '',
  // 甲方（采购方）信息：用于供应商结算单抬头（对外单据）
  company: { name: '', taxId: '', contact: '', phone: '', address: '' },
  // 供应商结算单（对外可分发）选项
  supplierStatement: {
    enabled: true,        // 是否生成
    split: true,          // true = 每个供应商一个独立文件（可直接外发）；false = 一个文件多 sheet
    dir: '供应商结算单',   // 输出子目录（相对 outDir）
    title: '供应商结算单',
    prefix: 'JS',         // 单据编号前缀
    dueDay: 20,           // 对账截止日（次月第几天）
    showQtyDetail: false, // 是否在单据里展示支付/退款/净完成件数明细（默认不展示，避免暴露平台经营数据）
    amountInWords: true,  // 是否打印金额大写
    signature: true,      // 是否带签章栏
    includeEmpty: false,  // 本期无结算的供应商是否也出单
    footerNote: '',
  },
  // 结算月汇总查询区间（浏览器型适配器用）
  settleSummaryStart: '',
  settleSummaryEnd: '',
  /**
   * 平台官方开放 API（直连）配置。浏览器取数慢、或想做成无人值守定时任务时用它。
   * 只有实现了 kind:"openapi" 的适配器会读这一段（目前是 wxstore-openapi）。
   *
   * 【凭证安全】优先用环境变量，其次才写在这里。
   *   推荐：WXSTORE_APPID / WXSTORE_APPSECRET（或 openApi.appIdEnv / appSecretEnv 指定的名字）
   *   不建议：把 AppSecret 明文写进配置文件（配置文件常被复制、上传、进版本库）
   * 切换数据来源：adapter 改成 "wxstore-openapi"，其余配置（供应商、映射、月份）完全不用改。
   */
  openApi: {
    baseUrl: '',            // 留空用适配器默认值（https://api.weixin.qq.com）；可用于指向测试环境
    appId: '',              // AppID（建议改用环境变量）
    appSecret: '',          // AppSecret（强烈建议改用环境变量）
    appIdEnv: '',           // 读取 AppID 的环境变量名，留空用适配器默认
    appSecretEnv: '',       // 读取 AppSecret 的环境变量名，留空用适配器默认
    tokenPath: '',          // access_token 缓存文件，留空用 <workDir>/openapi/token.json
    forceRefreshToken: false, // 强制刷新 token（会作废旧 token，慎用）
    concurrency: 6,         // 并发请求数；被限流时脚本会自动降并发
    interval: 120,          // 每次请求的最小间隔 ms（并发模式下的节流）
    retry: 3,               // 失败重试次数（指数退避）
    timeoutMs: 20000,       // 单次请求超时
    pageSize: 100,          // 每页条数
    maxPages: 500,          // 安全上限（正常由 total_count / has_more 决定终止）
    usePageCtx: false,      // 订单流水是否用 page_ctx 上下文分页（官方建议，保证不重不漏）
  },
};

function parseArgs(argv) {
  const out = { config: '', positional: [] };
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--config' || a === '-c') { out.config = argv[++i] || ''; }
    else if (a.startsWith('--config=')) { out.config = a.slice(9); }
    else out.positional.push(a);
  }
  return out;
}

function loadConfig(explicitPath) {
  const args = parseArgs(process.argv);
  const p = explicitPath || args.config || process.env.PNL_CONFIG || './pnl.config.json';
  let user = {};
  if (fs.existsSync(p)) {
    const raw = fs.readFileSync(p, 'utf8').replace(/^\uFEFF/, '');
    user = JSON.parse(raw);
    console.log(`[config] loaded: ${path.resolve(p)}`);
  } else {
    throw new Error(`未找到配置 ${path.resolve(p)}；请从 config.example.json 建立本次实际业务配置`);
  }
  const cfg = Object.assign({}, DEFAULT_CONFIG, user);
  cfg.__configPath = path.resolve(p);
  cfg.workDir = path.resolve(cfg.workDir);
  cfg.statePath = path.resolve(cfg.statePath);
  cfg.outDir = path.resolve(cfg.outDir);
  fs.mkdirSync(cfg.workDir, { recursive: true });
  fs.mkdirSync(cfg.outDir, { recursive: true });
  if (!cfg.months.length) cfg.months = cfg.reportMonth ? [cfg.reportMonth] : [];
  if (!cfg.reportMonth && cfg.months.length) cfg.reportMonth = cfg.months[cfg.months.length - 2] || cfg.months[cfg.months.length - 1];
  return cfg;
}

/* ------------------------------------------------------------------ *
 * 3. 适配器元信息
 *    adapters/<name>/adapter.json 描述该平台的：展示名、费用科目规则、
 *    字段映射（供文件导入与文档）、口径提示。核心引擎只读这份元信息，
 *    因此新增平台无需改动 engine/。
 * ------------------------------------------------------------------ */
const ADAPTER_DIR = path.join(__dirname, 'adapters');

function adapterDir(name) { return path.join(ADAPTER_DIR, name); }

/**
 * 读取适配器元信息。支持 baseAdapter 继承：同一平台的多种取数方式
 * （例如 wxstore 后台导出 / wxstore-openapi 官方 API）可以只写差异部分，
 * 费用规则、口径提示、字段映射直接从基础适配器继承，避免两份口径各自漂移。
 */
function loadAdapter(name, seen = []) {
  const p = path.join(adapterDir(name), 'adapter.json');
  if (!fs.existsSync(p)) {
    throw new Error(`未找到适配器 "${name}"（期望 ${p}）。可选：${listAdapters().join(', ')}`);
  }
  const raw = JSON.parse(fs.readFileSync(p, 'utf8').replace(/^\uFEFF/, ''));
  let merged = raw;
  if (raw.baseAdapter && raw.baseAdapter !== name && !seen.includes(raw.baseAdapter)) {
    const base = loadAdapter(raw.baseAdapter, [...seen, name]);
    merged = Object.assign({}, base, raw, {
      name,
      feeRules: (raw.feeRules && raw.feeRules.length) ? raw.feeRules : base.feeRules,
      fieldMap: Object.assign({}, base.fieldMap, raw.fieldMap || {}),
      // 口径提示合并：基础在前、差异在后，继承者可以补充「本取数方式特有」的提示
      notes: [...(base.notes || []), ...(raw.notes || [])],
      apiReference: Object.assign({}, base.apiReference, raw.apiReference || {}),
    });
  }
  return Object.assign({
    name,
    label: name,
    kind: 'browser',          // browser | file | openapi
    adLabel: '推广费',
    feeRules: [],
    notes: [],
  }, merged);
}

function listAdapters() {
  if (!fs.existsSync(ADAPTER_DIR)) return [];
  return fs.readdirSync(ADAPTER_DIR, { withFileTypes: true })
    .filter((d) => d.isDirectory() && fs.existsSync(path.join(ADAPTER_DIR, d.name, 'adapter.json')))
    .map((d) => d.name);
}

/* ------------------------------------------------------------------ *
 * 4. 浏览器（Playwright + 本机 Chrome）
 *    - 必须使用 channel:'chrome'（系统 Chrome），Playwright 自带 Chromium 易被识别
 *    - 必须注入反自动化检测脚本，否则部分平台会把页面重置为空白
 * ------------------------------------------------------------------ */
const STEALTH = () => {
  try { Object.defineProperty(Navigator.prototype, 'webdriver', { get: () => undefined, configurable: true }); } catch (e) {}
  try { window.chrome = window.chrome || { runtime: {} }; } catch (e) {}
  try {
    const orig = window.navigator.permissions && window.navigator.permissions.query;
    if (orig) {
      window.navigator.permissions.query = (p) =>
        p && p.name === 'notifications' ? Promise.resolve({ state: Notification.permission }) : orig(p);
    }
  } catch (e) {}
  try {
    Object.defineProperty(navigator, 'languages', { get: () => ['zh-CN', 'zh', 'en'], configurable: true });
  } catch (e) {}
};

const LAUNCH_ARGS = ['--disable-blink-features=AutomationControlled'];

async function launchBrowser(cfg, opts = {}) {
  const PW = resolveModule('playwright-core');
  const browser = await PW.chromium.launch({
    channel: 'chrome',
    headless: opts.headless !== false,
    args: opts.maximized ? [...LAUNCH_ARGS, '--start-maximized'] : LAUNCH_ARGS,
  });
  const ctxOpts = {
    viewport: opts.viewport === null ? null : (opts.viewport || { width: 1680, height: 950 }),
    locale: 'zh-CN',
    timezoneId: 'Asia/Shanghai',
  };
  if (opts.useState !== false && fs.existsSync(cfg.statePath)) ctxOpts.storageState = cfg.statePath;
  const ctx = await browser.newContext(ctxOpts);
  await ctx.addInitScript(STEALTH);
  return { browser, ctx };
}

async function saveState(ctx, cfg) {
  fs.mkdirSync(path.dirname(cfg.statePath), { recursive: true });
  await ctx.storageState({ path: cfg.statePath });
  console.log(`[state] saved → ${cfg.statePath}`);
}

/* ------------------------------------------------------------------ *
 * 5. 数据读写与工具
 * ------------------------------------------------------------------ */
const readJSON = (p, fallback = null) => (fs.existsSync(p) ? JSON.parse(fs.readFileSync(p, 'utf8').replace(/^\uFEFF/, '')) : fallback);
const writeJSON = (p, v) => { fs.mkdirSync(path.dirname(p), { recursive: true }); fs.writeFileSync(p, JSON.stringify(v, null, 1)); };
const tmp = (cfg, name) => path.join(cfg.workDir, name);

/** 分 → 元（适配器在处理平台原始数据时使用；标准模型内部一律用元） */
const cents = (v) => (v == null ? 0 : v) / 100;
/** 保留两位小数 */
const r2 = (v) => Math.round((v || 0) * 100) / 100;
/** 数值安全转换：去掉千分位、货币符号、百分号 */
function num(v) {
  if (v == null || v === '') return 0;
  if (typeof v === 'number') {
    if (!Number.isFinite(v)) throw new Error('金额必须是有限数值');
    return v;
  }
  const s = String(v).replace(/[,\s￥¥$元件单]/g, '').replace(/%$/, '');
  const n = Number(s);
  if (!Number.isFinite(n)) throw new Error(`无法识别数值：${v}`);
  return n;
}
/**
 * 百分数 → 数值（标准模型里费率一律存「百分数数值」，如 0.6 表示 0.6%）
 * 兼容 '0.6%' / '0.6' / 0.6 三种写法，均返回 0.6。
 */
const pctNum = (v) => {
  if (v == null || v === '') return 0;
  const n = parseFloat(String(v).replace(/[%\s]/g, ''));
  return isFinite(n) ? n : 0;
};
/** 小数形式的比例 → 百分数数值（0.006 → 0.6）。仅当明确知道导出列存的是小数比例时使用 */
const fracPct = (v) => {
  const n = num(v);
  return n > 0 && n <= 1 ? n * 100 : n;
};
/** 金额求和 */
const sum = (rows, field) => (rows || []).reduce((s, r) => s + (Number(r[field]) || 0), 0);
/** 接口返回的 data 元素可能是 JSON 字符串，需统一解析 */
const norm = (rows) => (rows || []).map((r) => (typeof r === 'string' ? JSON.parse(r) : r));
/** 统一日期为 YYYY-MM-DD HH:mm:ss（兼容时间戳秒/毫秒、ISO、斜杠日期） */
function dt(v) {
  if (v == null || v === '') return '';
  if (typeof v === 'number' || /^\d{10}$/.test(String(v))) {
    const n = Number(v);
    const ms = String(Math.trunc(n)).length <= 10 ? n * 1000 : n;
    const d = new Date(ms);
    return isNaN(d) ? '' : fmtDate(d);
  }
  const s = String(v).trim().replace(/\//g, '-');
  const d = new Date(s.replace(' ', 'T'));
  return isNaN(d) ? String(v).trim() : fmtDate(d);
}
function fmtDate(d) {
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}
/** 从日期文本取 YYYY-MM */
function ymOf(v) {
  const s = dt(v);
  const m = s.match(/^(\d{4})-(\d{2})/);
  return m ? `${m[1]}-${m[2]}` : '';
}

/** YYYY-MM → { ym, year, month, cn: '2026年7月', short: '7月' } */
function monthInfo(ym) {
  const [y, m] = String(ym).split('-');
  return { ym, year: Number(y), month: Number(m), cn: `${y}年${Number(m)}月`, short: `${Number(m)}月` };
}

/** 取月份的最后一天，构造日期区间（用于接口查询） */
function monthRange(ym) {
  const [y, m] = ym.split('-').map(Number);
  const last = new Date(y, m, 0).getDate();
  return { start: `${ym}-01 00:00:00`, end: `${ym}-${String(last).padStart(2, '0')} 23:59:59` };
}

/** 按字段去重合并（用于文件分次导入） */
function mergeBy(rows, keyFn) {
  const map = new Map();
  for (const r of rows || []) {
    const k = keyFn(r);
    if (k == null || k === '') { map.set(`__${map.size}`, r); continue; }
    map.set(String(k), r);
  }
  return [...map.values()];
}

module.exports = {
  resolveModule, loadConfig, parseArgs, DEFAULT_CONFIG,
  loadAdapter, listAdapters, adapterDir,
  launchBrowser, saveState, STEALTH, LAUNCH_ARGS,
  readJSON, writeJSON, tmp, cents, r2, num, pctNum, fracPct, sum, norm, dt, ymOf, monthInfo, monthRange, mergeBy,
};
