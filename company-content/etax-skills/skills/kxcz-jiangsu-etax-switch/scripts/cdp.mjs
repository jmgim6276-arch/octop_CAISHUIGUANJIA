#!/usr/bin/env node
/**
 * 江苏电子税务局 CDP 公共层
 *
 * 说明：本文件在 jiangsu-etax-login 与 jiangsu-etax-switch 两个技能中各存一份，
 *       目的是让每个技能都能单独安装、单独运行，不跨技能 import。
 *       修改时请同步两份。
 *
 * 依赖：Node >= 22（内置 WebSocket，无需 npm 依赖）
 */

import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';

export const PORT = Number(process.env.ETAX_CDP_PORT || 9333);
export const HOME_URL = 'https://etax.jiangsu.chinatax.gov.cn/';
export const LOGINB_URL = 'https://etax.jiangsu.chinatax.gov.cn:8443/loginb/';
export const HOST_SUFFIXES = ['etax.jiangsu.chinatax.gov.cn', 'tpass.jiangsu.chinatax.gov.cn'];

export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export function fail(msg, code = 1) {
  console.error('ERROR ' + msg);
  process.exit(code);
}

export function note(msg) {
  console.error('INFO ' + msg);
}

export function warn(msg) {
  console.error('WARN ' + msg);
}

export function httpJson(urlPath) {
  return new Promise((resolve, reject) => {
    const req = http.get({ host: '127.0.0.1', port: PORT, path: urlPath, timeout: 5000 }, (res) => {
      let d = '';
      res.on('data', (c) => (d += c));
      res.on('end', () => {
        try { resolve(JSON.parse(d)); } catch (e) { reject(new Error('非 JSON 响应: ' + d.slice(0, 80))); }
      });
    });
    req.on('timeout', () => { req.destroy(); reject(new Error('CDP 端口响应超时')); });
    req.on('error', reject);
  });
}

export class CDP {
  constructor(ws) { this.ws = ws; this.seq = 0; this.pending = new Map(); }

  static async attach(wsUrl) {
    const ws = new WebSocket(wsUrl);
    await new Promise((res, rej) => {
      const timer = setTimeout(() => rej(new Error('WebSocket 连接超时')), 8000);
      ws.addEventListener('open', () => { clearTimeout(timer); res(); }, { once: true });
      ws.addEventListener('error', () => { clearTimeout(timer); rej(new Error('WebSocket 连接失败')); }, { once: true });
    });
    const cdp = new CDP(ws);
    ws.addEventListener('message', (ev) => {
      let m; try { m = JSON.parse(ev.data); } catch { return; }
      if (m.id && cdp.pending.has(m.id)) { cdp.pending.get(m.id)(m); cdp.pending.delete(m.id); }
    });
    await cdp.send('Runtime.enable');
    await cdp.send('Page.enable');
    return cdp;
  }

  send(method, params = {}) {
    return new Promise((resolve, reject) => {
      const id = ++this.seq;
      const timer = setTimeout(() => { this.pending.delete(id); reject(new Error('CDP 超时: ' + method)); }, 20000);
      this.pending.set(id, (m) => { clearTimeout(timer); resolve(m); });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  async eval(expression) {
    const r = await this.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (r.error) throw new Error('CDP 错误: ' + JSON.stringify(r.error));
    const det = r.result?.exceptionDetails;
    if (det) throw new Error('页面 JS 异常: ' + (det.exception?.description || det.text));
    return r.result?.result?.value;
  }

  async mouse(type, x, y, extra = {}) {
    await this.send('Input.dispatchMouseEvent', { type, x, y, button: 'none', buttons: 0, ...extra });
  }

  /** 悬停：单次 mouseMoved 常不触发 Vue 菜单，需连发两次 */
  async hoverAt(x, y) {
    await this.mouse('mouseMoved', x, y);
    await sleep(150);
    await this.mouse('mouseMoved', x, y);
    await sleep(350);
  }

  /** 真实鼠标点击：.click() 对 Vue 组件无效，必须走 moved → pressed → released */
  async clickAt(x, y) {
    await this.mouse('mouseMoved', x, y);
    await sleep(80);
    await this.send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', buttons: 1, clickCount: 1 });
    await sleep(60);
    await this.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', buttons: 0, clickCount: 1 });
    await sleep(250);
  }

  /** 输入框赋值：先聚焦，再逐字 Backspace 清空（CDP 下 Ctrl+A 不可靠），最后 insertText */
  async fillAt(x, y, text) {
    await this.clickAt(x, y);
    const len = await this.eval(`(document.activeElement && typeof document.activeElement.value === 'string' ? document.activeElement.value.length : 0)`);
    for (let i = 0; i < len; i++) {
      await this.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Backspace', code: 'Backspace', windowsVirtualKeyCode: 8, nativeVirtualKeyCode: 8 });
      await this.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Backspace', code: 'Backspace', windowsVirtualKeyCode: 8, nativeVirtualKeyCode: 8 });
    }
    await sleep(150);
    await this.send('Input.insertText', { text });
    await sleep(250);
  }

  async press(key) {
    const map = { Enter: 13, Escape: 27, Tab: 9 };
    const vk = map[key] || 0;
    await this.send('Input.dispatchKeyEvent', { type: 'keyDown', key, code: key, windowsVirtualKeyCode: vk, nativeVirtualKeyCode: vk });
    await this.send('Input.dispatchKeyEvent', { type: 'keyUp', key, code: key, windowsVirtualKeyCode: vk, nativeVirtualKeyCode: vk });
  }

  async navigate(url) {
    await this.send('Page.navigate', { url });
    await sleep(1200);
  }

  async shotFile(file, clip, scale = 1) {
    const params = { format: 'png' };
    if (clip) params.clip = { ...clip, scale };
    const r = await this.send('Page.captureScreenshot', params);
    const b64 = r.result?.data;
    if (!b64) throw new Error('截图失败：无数据返回');
    fs.mkdirSync(path.dirname(path.resolve(file)), { recursive: true });
    fs.writeFileSync(file, Buffer.from(b64, 'base64'));
    return path.resolve(file);
  }

  close() { try { this.ws.close(); } catch {} }
}

// ---------- 页面工具 ----------

export function isEtaxPage(t) {
  return t.type === 'page' && HOST_SUFFIXES.some((h) => (t.url || '').includes(h));
}

export async function pickPages() {
  let list;
  try {
    list = await httpJson('/json/list');
  } catch (e) {
    fail('连不上调试端口 ' + PORT + '。( ' + e.message + ' ) ' + browserHint());
  }
  const pages = list.filter(isEtaxPage);
  if (!pages.length) fail('没有找到电子税务局标签页。请确认浏览器已打开 ' + HOME_URL);
  // 多标签时优先工作台，其次身份切换页，再次站点首页，最后才是登录页
  const rank = (p) => (p.url.includes('/loginb') ? 0 : (p.url.includes('/identitySwitch') ? 1 : (p.url.includes('etax.jiangsu') ? 2 : 3)));
  pages.sort((a, b) => rank(a) - rank(b));
  return pages;
}

export const INFO_EXPR = `(() => {
  const body = document.body.innerText || '';
  const nameEl = document.querySelector('.leftTopItem .title');
  const gradeEl = document.querySelector('.leftTopItem .Atext');
  const usccEl = [...document.querySelectorAll('div,span,p')].find((e) => {
    const t = (e.innerText || '').trim();
    return /^[0-9A-Z]{18}$/.test(t) && e.getBoundingClientRect().top < 220;
  });
  const usccMatch = (usccEl ? usccEl.innerText.trim() : (body.match(/\\b9[0-9A-Z]{17}\\b/) || [''])[0]) || null;
  const onLoginForm = /#\\/login/.test(location.href) || body.includes('扫一扫');
  const onSwitchPage = location.href.includes('identitySwitch');
  const mCompany = body.match(/纳税人名称：\\s*([^\\n]{2,40})/);
  const company = nameEl && nameEl.innerText.trim()
    ? nameEl.innerText.trim()
    : (mCompany ? mCompany[1].trim() : null);
  const loggedIn = !onLoginForm && (!!(nameEl && nameEl.innerText.trim()) || onSwitchPage || body.includes('我要办税'));
  return {
    url: location.href.split('?')[0],
    host: location.host,
    title: document.title,
    onLoginPage: !loggedIn && /tpass/.test(location.host),
    onSwitchPage,
    loggedIn,
    company,
    grade: gradeEl ? gradeEl.innerText.replace(/\\s+/g, ' ').trim() : null,
    uscc: usccMatch || null,
    deadline: (body.match(/距本月征期结束仅剩\\s*\\d+\\s*天/) || [''])[0],
    ready: body.length > 200
  };
})()`;

export async function pageInfo(cdp) {
  return await cdp.eval(INFO_EXPR);
}

/** 优先选已登录的标签页，避开残留的未登录旧标签 */
export async function connect() {
  const pages = await pickPages();
  let fallback = null;
  let firstInfo = null;
  for (const p of pages) {
    let cdp;
    try {
      cdp = await CDP.attach(p.webSocketDebuggerUrl);
    } catch {
      continue;
    }
    let info = null;
    try {
      info = await pageInfo(cdp);
    } catch {
      info = null;
    }
    if (info && (info.loggedIn || info.onSwitchPage)) {
      if (fallback) fallback.close();
      cdp.pageUrl = p.url;
      cdp.pageId = p.id;
      return cdp;
    }
    if (!fallback) {
      fallback = cdp;
      fallback.pageId = p.id;
      firstInfo = info;
    } else {
      cdp.close();
    }
  }
  if (!fallback) fail('无法连接任何电子税务局标签页');
  fallback.pageUrl = pages[0].url;
  fallback.initialInfo = firstInfo;
  return fallback;
}

/** 返回可见元素的中心坐标；kind: 'text' | 'selector' */
export async function findRect(cdp, kind, arg1, arg2) {
  let expr;
  if (kind === 'text') {
    expr = `(() => {
      const norm = (s) => (s || '').replace(/\\s+/g, '');
      const want = norm(${JSON.stringify(arg1)});
      const exact = ${arg2 === undefined ? 'true' : JSON.stringify(!!arg2)};
      const cands = [...document.querySelectorAll('a,span,div,button,li,p,label')].filter(e => {
        const t = norm(e.innerText);
        if (!(exact ? t === want : t.includes(want))) return false;
        const r = e.getBoundingClientRect();
        if (r.width < 4 || r.height < 4) return false;
        // 逐级确认没有 display:none / visibility:hidden 的祖先
        for (let p = e; p && p !== document.body; p = p.parentElement) {
          const ps = getComputedStyle(p);
          if (ps.display === 'none' || ps.visibility === 'hidden' || Number(ps.opacity) === 0) return false;
        }
        const cx = r.x + r.width / 2, cy = r.y + r.height / 2;
        if (cx < 0 || cy < 0 || cx > innerWidth || cy > innerHeight) return false;
        // 真实命中测试：该点最上层元素必须是它自己或其子孙/祖先，避免隐藏副本坐标打偏
        const hit = document.elementFromPoint(cx, cy);
        if (!hit || !(e.contains(hit) || hit.contains(e))) return false;
        return true;
      });
      if (!cands.length) return null;
      const area = (el) => { const r = el.getBoundingClientRect(); return r.width * r.height; };
      cands.sort((a, b) => area(a) - area(b)); // 取最贴近文字的小元素
      const e = cands[0];
      const r = e.getBoundingClientRect();
      return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2), tag: e.tagName, text: (e.innerText || '').trim().slice(0, 20) };
    })()`;
  } else if (kind === 'selector') {
    expr = `(() => {
      const e = document.querySelector(${JSON.stringify(arg1)});
      if (!e || e.offsetParent === null) return null;
      const r = e.getBoundingClientRect();
      return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2), w: Math.round(r.width), h: Math.round(r.height), tag: e.tagName };
    })()`;
  } else {
    throw new Error('未知 findRect 类型');
  }
  return await cdp.eval(expr);
}

export async function clickText(cdp, text, exact = true) {
  const pos = await findRect(cdp, 'text', text, exact);
  if (!pos) return false;
  await cdp.clickAt(pos.x, pos.y);
  return true;
}

export async function waitFor(cdp, predicate, { timeout = 15000, interval = 500, label = '' } = {}) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    const info = await pageInfo(cdp);
    if (predicate(info)) return info;
    await sleep(interval);
  }
  if (label) warn('等待超时: ' + label);
  return null;
}

export async function waitForBody(cdp, keyword, timeout = 10000) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    const has = await cdp.eval(`(document.body.innerText || '').includes(${JSON.stringify(keyword)})`);
    if (has) return true;
    await sleep(400);
  }
  return false;
}

export function argValue(args, flag) {
  const i = args.indexOf(flag);
  if (i === -1) return null;
  return args[i + 1] || null;
}

// ---------- 浏览器启动 ----------

const EDGE_CANDIDATES = [
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
  process.env.LOCALAPPDATA
    ? path.join(process.env.LOCALAPPDATA, 'Microsoft', 'Edge', 'Application', 'msedge.exe')
    : ''
].filter(Boolean);

/** Windows 路径 → Git Bash 风格，便于直接粘进 Bash 执行 */
function toBashPath(p) {
  const abs = path.resolve(p).replace(/\\/g, '/');
  const m = abs.match(/^([A-Za-z]):(.*)$/);
  return m ? `/${m[1].toLowerCase()}${m[2]}` : abs;
}

export const DEFAULT_PROFILE = path.resolve(process.env.KXCZ_ETAX_PROFILE || '.kxcz/etax/edge-profile');

export function browserHint() {
  return '浏览器可能未启动或已被系统回收。执行 open 命令拿到启动指令，作为后台任务启动，或按 SKILL.md「启动调试浏览器」手动启动。';
}

/** 探测调试端口是否存活，返回版本信息对象或 null */
export async function probe() {
  try {
    return await httpJson('/json/version');
  } catch {
    return null;
  }
}

/**
 * 生成启动调试 Edge 的命令行（不实际启动）。
 *
 * 为什么不在这里直接 spawn：
 * 实测本机环境下，由脚本 spawn（含 detached + unref）或 PowerShell Start-Process
 * 或 `cmd /c start` 启动的 Edge，都会在**本次工具调用结束时被回收**，5~8 秒内端口即失效。
 * 只有作为「后台任务」启动（Bash 工具 + run_in_background）才能跨调用存活。
 * 因此本函数只返回命令串，由调用方按 SKILL.md 的方式以后台任务执行。
 */
export function launchCommand(startUrl = HOME_URL) {
  const exe = EDGE_CANDIDATES.find((p) => fs.existsSync(p)) || EDGE_CANDIDATES[0];
  return `"${exe}" --remote-debugging-port=${PORT} --remote-debugging-address=127.0.0.1 --user-data-dir="${DEFAULT_PROFILE}" --no-first-run --no-default-browser-check "${startUrl}"`;
}
