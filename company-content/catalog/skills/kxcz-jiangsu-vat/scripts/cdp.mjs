/**
 * CDP 轻封装 —— 只做增值税申报需要的那几件事
 *
 * 之所以自带一份而不复用其他技能的脚本：
 * 本技能需要"读页面文本 + 点坐标 + 帧内裁图"三种能力，且要能独立打包分发。
 * 依赖只到 Node 内置模块 + 全局 WebSocket（Node 22+）。
 */

import http from 'node:http';

export const PORT = Number(process.env.ETAX_CDP_PORT || 9333);
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export function httpJson(path, method = 'GET') {
  return new Promise((resolve, reject) => {
    const req = http.request(
      { host: '127.0.0.1', port: PORT, path, method, timeout: 8000 },
      (res) => {
        let d = '';
        res.on('data', (c) => (d += c));
        res.on('end', () => {
          try {
            resolve(d ? JSON.parse(d) : {});
          } catch {
            resolve({ raw: d });
          }
        });
      },
    );
    req.on('timeout', () => req.destroy(new Error('CDP 超时')));
    req.on('error', reject);
    req.end();
  });
}

export async function portAlive() {
  try {
    const v = await httpJson('/json/version');
    return !!(v && v.Browser);
  } catch {
    return false;
  }
}

export async function browserInfo() {
  try {
    return await httpJson('/json/version');
  } catch {
    return null;
  }
}

export async function listTabs() {
  const list = await httpJson('/json/list');
  return Array.isArray(list) ? list.filter((t) => t.type === 'page') : [];
}

export async function openTab(url) {
  return httpJson('/json/new?' + encodeURIComponent(url), 'PUT');
}

export async function closeTab(id) {
  try {
    return await httpJson('/json/close/' + id);
  } catch {
    return null;
  }
}

/** 按 URL 片段找标签页；match 可为字符串或正则 */
export async function findTab(match) {
  const tabs = await listTabs();
  const test = typeof match === 'string' ? (u) => u.includes(match) : (u) => match.test(u);
  return tabs.find((t) => test(t.url || '')) || null;
}

export class Session {
  constructor(ws, tab) {
    this.ws = ws;
    this.tab = tab;
    this.seq = 0;
    this.pending = new Map();
    ws.addEventListener('message', (ev) => {
      let m;
      try {
        m = JSON.parse(ev.data);
      } catch {
        return;
      }
      if (m.id && this.pending.has(m.id)) {
        this.pending.get(m.id)(m);
        this.pending.delete(m.id);
      }
    });
  }

  static async attach(match) {
    const tab = typeof match === 'object' && match ? match : await findTab(match);
    if (!tab) throw new Error('没有找到匹配的标签页: ' + String(match));
    const ws = new WebSocket(tab.webSocketDebuggerUrl);
    await new Promise((res, rej) => {
      ws.addEventListener('open', res, { once: true });
      ws.addEventListener('error', () => rej(new Error('CDP 连接失败')), { once: true });
      setTimeout(() => rej(new Error('CDP 连接超时')), 8000);
    });
    const s = new Session(ws, tab);
    await s.send('Page.enable');
    await s.send('Runtime.enable');
    return s;
  }

  send(method, params = {}) {
    return new Promise((resolve, reject) => {
      const id = ++this.seq;
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error('CDP 调用超时: ' + method));
      }, 30000);
      this.pending.set(id, (m) => {
        clearTimeout(timer);
        if (m.error) reject(new Error(m.error.message || JSON.stringify(m.error)));
        else resolve(m.result);
      });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  /** 在页面里求值，返回可序列化的值 */
  async eval(expression, { awaitPromise = true } = {}) {
    const r = await this.send('Runtime.evaluate', {
      expression,
      returnByValue: true,
      awaitPromise,
      timeout: 25000,
    });
    if (r && r.exceptionDetails) {
      const d =
        (r.exceptionDetails.exception && r.exceptionDetails.exception.description) ||
        r.exceptionDetails.text ||
        '未知异常';
      throw new Error('页面 JS 异常: ' + String(d).slice(0, 300));
    }
    return r && r.result ? r.result.value : undefined;
  }

  /** 求值并解析 JSON（页面里统一 return JSON.stringify(...)） */
  async evalJson(expression) {
    const v = await this.eval(expression);
    if (typeof v !== 'string') return v;
    try {
      return JSON.parse(v);
    } catch {
      return v;
    }
  }

  async text() {
    return this.eval("document.body.innerText.replace(/\\s+/g,' ')");
  }

  async url() {
    return this.eval('location.href');
  }

  async navigate(url) {
    await this.send('Page.navigate', { url });
  }

  async click(x, y) {
    const base = { x, y, button: 'left', clickCount: 1 };
    await this.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y, button: 'none' });
    await sleep(40);
    await this.send('Input.dispatchMouseEvent', { type: 'mousePressed', ...base });
    await sleep(60);
    await this.send('Input.dispatchMouseEvent', { type: 'mouseReleased', ...base });
  }

  async type(text) {
    await this.send('Input.insertText', { text });
  }

  async key(keyName) {
    const map = { Escape: 27, Enter: 13, Tab: 9, Backspace: 8 };
    const code = map[keyName] || 0;
    await this.send('Input.dispatchKeyEvent', {
      type: 'keyDown',
      key: keyName,
      windowsVirtualKeyCode: code,
      nativeVirtualKeyCode: code,
    });
    await this.send('Input.dispatchKeyEvent', {
      type: 'keyUp',
      key: keyName,
      windowsVirtualKeyCode: code,
      nativeVirtualKeyCode: code,
    });
  }

  /** 截图；clip 为 CSS 像素矩形，scale 放大倍数 */
  async shot(file, { clip = null, scale = 1 } = {}) {
    const fs = await import('node:fs');
    const params = { format: 'png' };
    if (clip) params.clip = { ...clip, scale };
    const r = await this.send('Page.captureScreenshot', params);
    if (!r || !r.data) throw new Error('截图失败');
    fs.writeFileSync(file, Buffer.from(r.data, 'base64'));
    return file;
  }

  /** 轮询页面，直到 match(text) 为真 */
  async waitFor(fn, { timeout = 20000, interval = 400, what = '条件' } = {}) {
    const t0 = Date.now();
    let last = null;
    while (Date.now() - t0 < timeout) {
      try {
        const v = await fn();
        if (v) return v;
        last = v;
      } catch {
        /* 页面切换中，忽略 */
      }
      await sleep(interval);
    }
    throw new Error(`等待超时: ${what}${last ? '（最后一次: ' + String(last).slice(0, 120) + '）' : ''}`);
  }

  close() {
    try {
      this.ws.close();
    } catch {
      /* ignore */
    }
  }
}

/** 在页面里按文字找元素并返回中心坐标 */
export function locatorJS(text, { maxWidth = 0, maxX = 0 } = {}) {
  return `(() => {
    const want = ${JSON.stringify(text)};
    const cands = [...document.querySelectorAll('button,a,span,div,li')]
      .filter(e => e.textContent.trim() === want && e.children.length <= 2);
    const hits = cands.map(e => { const r = e.getBoundingClientRect(); return { e, r }; })
      .filter(o => o.r.width > 0 && o.r.height > 0)
      .filter(o => ${maxWidth} ? o.r.width <= ${maxWidth} : true)
      .filter(o => ${maxX} ? o.r.x < ${maxX} : true)
      .sort((a, b) => a.r.width - b.r.width);
    if (!hits.length) return JSON.stringify({ ok: false });
    const r = hits[0].r;
    return JSON.stringify({ ok: true, x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2), w: Math.round(r.width) });
  })()`;
}
