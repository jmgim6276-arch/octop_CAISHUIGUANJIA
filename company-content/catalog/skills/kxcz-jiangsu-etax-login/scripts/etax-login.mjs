#!/usr/bin/env node
/**
 * 江苏省电子税务局 —— 扫码登录 CLI
 *
 * 只负责「打开 → 点登录 → 抓二维码 → 等扫码成功 → 读企业信息」。
 * 不涉及身份切换、不涉及任何申报操作。
 *
 * 用法：node etax-login.mjs <command> [args]
 *
 * 命令：
 *   probe                      只探调试端口是否存活，不碰页面
 *   open [--url <url>]         启动调试模式 Edge（已在跑则复用）
 *   status                     当前页面/登录状态/企业信息
 *   login [--qr <path>]        打开登录页、点「登录」、抓二维码存盘
 *   wait [--timeout 180]       轮询直到扫码成功
 *   js <expression>            在页面执行 JS（逃生口）
 *   shot <path>                整页截图（逃生口）
 *
 * 环境变量：ETAX_CDP_PORT（默认 9222）
 */

import fs from 'node:fs';
import {
  CDP, HOME_URL, LOGINB_URL, PORT,
  argValue, browserHint, clickText, connect, fail, launchCommand, note,
  pageInfo, probe, sleep, waitFor
} from './cdp.mjs';

// ---------- 命令实现 ----------

async function cmdProbe() {
  const v = await probe();
  if (!v) {
    console.log(JSON.stringify({ ok: false, port: PORT, hint: browserHint() }, null, 2));
    process.exit(0);
  }
  console.log(JSON.stringify({ ok: true, port: PORT, browser: v.Browser || null, webSocketDebuggerUrl: v.webSocketDebuggerUrl || null }, null, 2));
}

async function cmdOpen(args) {
  const url = argValue(args, '--url') || HOME_URL;
  const alive = await probe();
  if (alive) {
    console.log(JSON.stringify({
      ok: true, already: true, port: PORT, browser: alive.Browser || null,
      hint: '调试端口已在监听，无需启动。若标签页不对，执行 login 会自动导航。'
    }, null, 2));
    return;
  }
  console.log(JSON.stringify({
    ok: false,
    needsLaunch: true,
    port: PORT,
    command: launchCommand(url),
    why: '浏览器未启动。请把 command 作为「后台任务」执行（Bash 工具 + run_in_background: true）。直接 spawn / Start-Process / cmd start 启动的进程会在本次调用结束时被回收。',
    thenRun: 'probe 确认端口存活后执行 login'
  }, null, 2));
  process.exit(3);
}

async function cmdStatus() {
  const cdp = await connect();
  const info = await pageInfo(cdp);
  console.log(JSON.stringify({
    ...info,
    hint: info.loggedIn ? null : '未登录。执行 login 命令抓二维码，或扫完码后执行 wait。'
  }, null, 2));
  cdp.close();
}

/**
 * 二维码定位启发式（2026-10-26 修正版）
 *
 * 旧版把 div 也算进候选并按"最小"排序，结果命中了页面上一个空的 175×175 占位 div，
 * 截出来是纯白图，用户扫不了。修正要点：
 *   1. 只认 canvas 和 img —— 只有这两类真的承载图形
 *   2. img 必须是 data:/blob: 内联图，或 src 命中 qr|code|erweima，排除 logo/图标
 *   3. canvas 优先于 img，命中关键词的优先于未命中，最后按"大"排序（不再是"小"）
 */
const QR_EXPR = `(() => {
  const cands = [...document.querySelectorAll('canvas, img')].filter(e => {
    if (e.offsetParent === null) return false;
    if (e.tagName === 'IMG') {
      const s = e.currentSrc || e.src || '';
      const inline = /^data:image/i.test(s) || /^blob:/i.test(s);
      const hinted = /qr|code|erweima/i.test(s + ' ' + (e.className || '') + ' ' + (e.id || ''));
      if (!inline && !hinted) return false;
      if (e.naturalWidth && e.naturalWidth < 80) return false;
    }
    const r = e.getBoundingClientRect();
    const side = Math.min(r.width, r.height);
    return side >= 100 && side < 400 && Math.abs(r.width - r.height) < 40;
  });
  if (!cands.length) return null;
  const score = (e) => {
    let s = 0;
    if (e.tagName === 'CANVAS') s += 4;
    const hint = ((e.className || '') + ' ' + (e.id || '') + ' ' + (e.src || '')).toLowerCase();
    if (/qr|erweima|code/.test(hint)) s += 2;
    return s;
  };
  cands.sort((a, b) => (score(b) - score(a)) || (b.getBoundingClientRect().width - a.getBoundingClientRect().width));
  const e = cands[0];
  const r = e.getBoundingClientRect();
  return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height), tag: e.tagName };
})()`;

async function cmdLogin(args) {
  const qrPath = argValue(args, '--qr') || 'etax-qrcode.png';
  const cdp = await connect();
  let info = await pageInfo(cdp);

  // 已经登录：不重复走登录流程
  if (info.loggedIn) {
    console.log(JSON.stringify({
      ok: true,
      alreadyLoggedIn: true,
      company: info.company,
      uscc: info.uscc,
      grade: info.grade,
      deadline: info.deadline,
      next: '已登录，无需扫码。若要换企业，改用 jiangsu-etax-switch 技能。'
    }, null, 2));
    cdp.close();
    return;
  }

  // 停在登录页或页面没加载好：先回首页
  if (info.onLoginPage || !info.ready) {
    note('回到江苏站首页');
    await cdp.navigate(HOME_URL);
    await sleep(1800);
    info = await pageInfo(cdp);
  }

  // 点「登录」进入统一身份认证
  if (!info.onLoginPage) {
    const clicked = await clickText(cdp, '登录', true);
    if (!clicked) {
      note('首页没找到「登录」按钮，重新导航后再试');
      await cdp.navigate(HOME_URL);
      await sleep(2200);
      await clickText(cdp, '登录', true);
    }
  }

  const onLogin = await waitFor(cdp, (i) => i.onLoginPage, { timeout: 20000, interval: 700, label: '跳转统一身份认证页' });
  if (!onLogin) fail('未能跳转到登录页。可能页面结构变化，用 status / js 排查，或看 references/login-dom.md');

  // 等二维码渲染
  let rect = null;
  const deadline = Date.now() + 25000;
  while (Date.now() < deadline) {
    rect = await cdp.eval(QR_EXPR);
    if (rect) break;
    await sleep(700);
  }
  if (!rect) fail('二维码未渲染出来，页面可能未加载完成。重跑 login，或用 shot 截整页看实际渲染');

  // 加 8px 白边、4 倍像素，提高手机扫码成功率
  const pad = 8;
  const saved = await cdp.shotFile(qrPath, {
    x: Math.max(0, rect.x - pad),
    y: Math.max(0, rect.y - pad),
    width: rect.w + pad * 2,
    height: rect.h + pad * 2
  }, 4);

  // 空白图检测：真正含二维码的 PNG 压缩后至少几十 KB，纯白底只有一两 KB
  let bytes = 0;
  try { bytes = fs.statSync(saved).size; } catch { /* ignore */ }
  if (bytes && bytes < 3000) {
    fail(`二维码截图疑似空白（仅 ${bytes} 字节），说明抓到的不是真图。用 shot 截整页核对；定位逻辑见 references/login-dom.md`);
  }

  console.log(JSON.stringify({
    ok: true,
    qrPath: saved,
    qrSize: rect.w + 'x' + rect.h,
    qrTag: rect.tag,
    bytes,
    pageUrl: onLogin.url,
    next: '把 qrPath 图片给用户扫（务必选「企业业务」）。扫完执行 wait 命令。二维码约 3~5 分钟过期。'
  }, null, 2));
  cdp.close();
}

async function cmdWait(args) {
  const timeout = Number(argValue(args, '--timeout') || 180) * 1000;
  const cdp = await connect();
  const deadline = Date.now() + timeout;
  const start = Date.now();
  let info = await pageInfo(cdp);

  while (Date.now() < deadline) {
    info = await pageInfo(cdp);
    if (info.loggedIn) {
      console.log(JSON.stringify({
        ok: true,
        loggedIn: true,
        elapsedSec: Math.round((Date.now() - start) / 1000),
        company: info.company,
        uscc: info.uscc,
        grade: info.grade,
        deadline: info.deadline,
        url: info.url
      }, null, 2));
      cdp.close();
      return;
    }
    await sleep(2500);
  }

  console.log(JSON.stringify({
    ok: false,
    loggedIn: false,
    waitedSec: Math.round((Date.now() - start) / 1000),
    hint: '超时未检测到登录。二维码可能已过期，重跑 login 换一张；或用户扫的是「自然人业务」，需改「企业业务」重扫。'
  }, null, 2));
  cdp.close();
}

async function cmdJs(args) {
  const expr = args.join(' ');
  if (!expr) fail('用法: js <expression>');
  const cdp = await connect();
  const val = await cdp.eval(expr);
  console.log(typeof val === 'string' ? val : JSON.stringify(val, null, 2));
  cdp.close();
}

async function cmdShot(args) {
  const out = args[0] || 'etax-shot.png';
  const cdp = await connect();
  const saved = await cdp.shotFile(out);
  console.log(JSON.stringify({ ok: true, path: saved }, null, 2));
  cdp.close();
}

function usage() {
  console.log(`江苏电子税务局 —— 扫码登录 CLI

  node etax-login.mjs probe
  node etax-login.mjs open [--url <url>]
  node etax-login.mjs status
  node etax-login.mjs login [--qr out.png]
  node etax-login.mjs wait [--timeout 180]
  node etax-login.mjs js "<expression>"
  node etax-login.mjs shot out.png`);
}

async function main() {
  const argv = process.argv.slice(2);
  const cmd = argv[0];
  const rest = argv.slice(1);
  switch (cmd) {
    case 'probe': return cmdProbe();
    case 'open': return cmdOpen(rest);
    case 'status': return cmdStatus();
    case 'login': return cmdLogin(rest);
    case 'wait': return cmdWait(rest);
    case 'js': return cmdJs(rest);
    case 'shot': return cmdShot(rest);
    default: usage(); process.exit(cmd ? 1 : 0);
  }
}

main().catch((e) => fail(e.message));
