#!/usr/bin/env node
/**
 * 江苏省电子税务局 —— 切换单位 CLI
 *
 * 前提：已经在调试浏览器里扫码登录成功（由 jiangsu-etax-login 负责）。
 * 本脚本只做「进入身份切换页 → 搜索企业 → 列出结果 → 完成切换」。
 * 不做登录、不做任何申报操作。
 *
 * 用法：node etax-switch.mjs <command> [args]
 *
 * 命令：
 *   status                             当前身份（哪家企业、税号、等级）
 *   list [keyword]                     打开身份切换页并按关键词过滤，输出企业清单
 *   switch <keyword> [--role 财务负责人|办税员]   完成切换
 *   js <expression>                    在页面执行 JS（逃生口）
 *   shot <path>                        整页截图（逃生口）
 *
 * 环境变量：ETAX_CDP_PORT（默认 9222）
 */

import {
  LOGINB_URL, argValue, clickText, connect, fail, httpJson,
  isEtaxPage, note, pageInfo, sleep, warn, waitFor, waitForBody
} from './cdp.mjs';

// ---------- 页面操作 ----------

/** 关掉残留的 Element UI 弹窗，避免遮罩挡住后续点击 */
async function dismissDialogs(cdp) {
  for (let i = 0; i < 3; i++) {
    const open = await cdp.eval(`[...document.querySelectorAll('.el-dialog,.el-message-box')].filter((e) => e.offsetParent !== null).length`);
    if (!open) return true;
    await cdp.press('Escape');
    await sleep(500);
  }
  await clickText(cdp, '取消', true);
  await sleep(400);
  const left = await cdp.eval(`[...document.querySelectorAll('.el-dialog,.el-message-box')].filter((e) => e.offsetParent !== null).length`);
  return left === 0;
}

/**
 * 悬停右上角用户入口展开菜单。
 * 热区不稳定：元素中心有时不弹出，需在元素内多点重试（左内边、右内边、子 span、元素中心）。
 */
async function openUserMenu(cdp) {
  const raw = await cdp.eval(`(() => {
    const out = [];
    const seen = new Set();
    const add = (el) => {
      if (!el) return;
      const r = el.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) return;
      const x = Math.round(r.x + r.width / 2), y = Math.round(r.y + r.height / 2);
      const k = x + ',' + y;
      if (seen.has(k)) return;
      seen.add(k); out.push({ x, y });
    };
    const host = document.querySelector('span.tdesign-demo-dropdown__text');
    if (host) {
      const r = host.getBoundingClientRect();
      out.push({ x: Math.round(r.x + 6), y: Math.round(r.y + r.height / 2) });
      out.push({ x: Math.round(r.x + r.width - 6), y: Math.round(r.y + r.height / 2) });
      add(host.querySelector('span'));
      add(host);
    }
    add(document.querySelector('img[class*=avatar], .avatar, header img'));
    return JSON.stringify(out);
  })()`);
  let list = [];
  try { list = JSON.parse(raw || '[]'); } catch {}

  for (const p of list) {
    await cdp.hoverAt(p.x, p.y);
    if (await waitForBody(cdp, '身份切换', 2500)) return true;
  }
  return false;
}

/** 关掉多余标签页：多标签同时在线会导致切换身份被踢下线 */
async function closeExtraTabs(cdp) {
  let list;
  try { list = await httpJson('/json/list'); } catch { return 0; }
  const extras = list.filter((t) => t.type === 'page' && isEtaxPage(t) && t.id !== cdp.pageId);
  for (const t of extras) {
    try { await httpJson('/json/close/' + t.id); } catch {}
  }
  if (extras.length) note('已关闭多余电子税务局标签 ' + extras.length + ' 个，避免切换时被踢下线');
  return extras.length;
}

async function openSwitchPage(cdp) {
  const info = await pageInfo(cdp);
  if (!info.loggedIn) {
    fail('当前未登录。请先用 jiangsu-etax-login 技能扫码登录，再执行本命令。');
  }
  if (info.url.includes('identitySwitch')) return true;

  await sleep(600);
  const opened = await openUserMenu(cdp);
  if (!opened) fail('悬停后未出现「身份切换」菜单（用户入口热区可能改版，见 references/switch-dom.md）');

  if (!(await clickText(cdp, '身份切换', true))) fail('点击「身份切换」失败');

  const onSwitch = await waitFor(cdp, (i) => i.url.includes('identitySwitch'), { timeout: 18000, interval: 700, label: '进入身份切换页' });
  if (!onSwitch) fail('未进入身份切换页');

  await waitForBody(cdp, '纳税人名称', 8000);
  return true;
}

const ROWS_EXPR = `(() => {
  const rows = [...document.querySelectorAll('tr')].map((tr) => {
    const tds = [...tr.querySelectorAll('td')].map((td) => (td.innerText || '').trim().replace(/\\s+/g, ''));
    return tds;
  }).filter((c) => c.length >= 5);
  const pager = (document.body.innerText.match(/共\\s*\\d+\\s*条/) || [''])[0];
  return { count: rows.length, pager, rows };
})()`;

async function searchCompanies(cdp, keyword) {
  await dismissDialogs(cdp);
  await openSwitchPage(cdp);

  const inputPos = await cdp.eval(`(() => {
    const e = [...document.querySelectorAll('input')].find(i => (i.placeholder || '').includes('纳税人名称'));
    if (!e || e.offsetParent === null) return null;
    const r = e.getBoundingClientRect();
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) };
  })()`);
  if (!inputPos) fail('找不到纳税人名称搜索框（页面结构可能变化）');

  if (keyword) {
    await cdp.fillAt(inputPos.x, inputPos.y, keyword);
    await submitSearch(cdp, keyword);
  }
  return await cdp.eval(ROWS_EXPR);
}

/** 点「查询」并确认过滤生效；不生效则回车兜底 */
async function submitSearch(cdp, keyword) {
  const btn = await cdp.eval(`(() => {
    const b = [...document.querySelectorAll('button')].find((e) =>
      (e.innerText || '').replace(/\\s+/g, '') === '查询' && e.className.includes('primary') && e.offsetParent !== null);
    if (!b) return null;
    const r = b.getBoundingClientRect();
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) };
  })()`);
  if (btn) await cdp.clickAt(btn.x, btn.y);

  for (let i = 0; i < 3; i++) {
    await sleep(1500);
    const applied = await cdp.eval(`(() => {
      const rows = [...document.querySelectorAll('tr')].map((tr) => (tr.innerText || '').replace(/\\s+/g, ''));
      return rows.some((t) => t.includes(${JSON.stringify(keyword)}));
    })()`);
    if (applied) return true;
    if (i === 0) await cdp.press('Enter');
  }
  warn('查询后列表未出现关键词「' + keyword + '」，可能确实无匹配');
  return false;
}

// ---------- 命令实现 ----------

async function cmdStatus() {
  const cdp = await connect();
  const info = await pageInfo(cdp);
  console.log(JSON.stringify({
    ...info,
    hint: info.loggedIn ? null : '未登录。先用 jiangsu-etax-login 技能扫码登录。'
  }, null, 2));
  cdp.close();
}

async function cmdList(args) {
  const keyword = args[0] || '';
  const cdp = await connect();
  await closeExtraTabs(cdp);
  const data = await searchCompanies(cdp, keyword);
  const rows = data.rows.map((c) => ({
    no: c[0], uscc: c[1], name: c[2], status: c[3], authority: c[4], action: c[5] || ''
  }));
  console.log(JSON.stringify({ ok: true, keyword, pager: data.pager, count: rows.length, rows }, null, 2));
  cdp.close();
}

async function cmdSwitch(args) {
  const keyword = args[0];
  if (!keyword) fail('用法: switch <企业名称关键词> [--role 财务负责人|办税员]');
  const role = argValue(args, '--role') || '财务负责人';

  const cdp = await connect();
  const before = await pageInfo(cdp);
  if (before.company && before.company.includes(keyword)) {
    console.log(JSON.stringify({
      ok: true, alreadyCurrent: true, company: before.company,
      uscc: before.uscc, grade: before.grade, hint: '当前已是该企业，未做任何切换'
    }, null, 2));
    cdp.close();
    return;
  }

  await closeExtraTabs(cdp);
  const data = await searchCompanies(cdp, keyword);
  if (!data.rows.length) fail('搜索「' + keyword + '」没有匹配企业');

  const hit = data.rows.find((c) => c[2].includes(keyword)) || (data.rows.length === 1 ? data.rows[0] : null);
  if (!hit) {
    console.log(JSON.stringify({
      ok: false, reason: '匹配到多家，请提供更精确的名称', candidates: data.rows.map((c) => c[2])
    }, null, 2));
    cdp.close();
    process.exit(2);
  }
  if (hit[3] && hit[3] !== '正常') warn('该企业状态: ' + hit[3]);

  // 点目标行的「切换」
  const btnPos = await cdp.eval(`(() => {
    const key = ${JSON.stringify(hit[2])};
    const tr = [...document.querySelectorAll('tr')].find((r) => (r.innerText || '').replace(/\\s+/g, '').includes(key));
    if (!tr) return null;
    const btn = [...tr.querySelectorAll('button, span, a')].find((e) => (e.innerText || '').replace(/\\s+/g, '') === '切换' && e.offsetParent !== null);
    if (!btn) return null;
    const r = btn.getBoundingClientRect();
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) };
  })()`);
  if (!btnPos) fail('找不到目标行的「切换」按钮');
  await cdp.clickAt(btnPos.x, btnPos.y);

  // 第一道确认框：数据丢失警告
  if (!(await waitForBody(cdp, '确认是否切换', 10000))) fail('未出现切换确认框');
  await clickText(cdp, '确定', true);
  await sleep(1200);

  // 第二道：身份类型选择（默认两个都未勾选）
  if (!(await waitForBody(cdp, '身份类型选择', 10000))) fail('未出现身份类型选择框');

  const radio = await cdp.eval(`(() => {
    const norm = (s) => (s || '').replace(/\\s+/g, '');
    const want = norm(${JSON.stringify(role)});
    const rs = [...document.querySelectorAll('.el-radio')].filter((e) => e.offsetParent !== null);
    const e = rs.find((x) => norm(x.innerText) === want) || rs[0];
    if (!e) return null;
    const r = e.getBoundingClientRect();
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2), text: (e.innerText || '').trim() };
  })()`);
  if (!radio) fail('找不到身份类型单选项');
  await cdp.clickAt(radio.x, radio.y);
  await sleep(400);

  const checked = await cdp.eval(`(() => {
    const rs = [...document.querySelectorAll('.el-radio')].filter((e) => e.offsetParent !== null);
    return rs.filter((e) => (e.className || '').includes('is-checked')).map((e) => (e.innerText || '').trim());
  })()`);
  if (!checked.length) fail('身份类型未勾选成功（Element UI 单选框需点到圆点上，重试）');

  if (!(await clickText(cdp, '确定', true))) fail('点击确定失败');

  // 等回工作台（不限定 loginb：站点有时落到根路径）
  let done = await waitFor(cdp, (i) => i.loggedIn && !!i.company && !i.onSwitchPage, { timeout: 28000, interval: 800, label: '切换后回到工作台' });
  if (!done) {
    note('未自动回工作台，尝试显式导航');
    await cdp.navigate(LOGINB_URL);
    done = await waitFor(cdp, (i) => i.loggedIn && !!i.company, { timeout: 12000, interval: 800, label: '兜底回工作台' });
  }
  if (!done) {
    // 区分两种失败：切换中途被要求重新认证（切换意图还挂着），vs 普通掉线
    let cur = '';
    try { cur = await cdp.eval('location.href'); } catch { cur = ''; }
    if (/mhzx\/api\/mh\/tpass\/code/.test(cur || '')) {
      fail('切换被中断：站点要求重新认证才能完成切换（登录页 redirect_uri 指向 mhzx 切换回调）。'
        + '重新扫码登录后，先执行 status 确认是否已经在目标企业，不要再切一次。'
        + '同一账号当天操作多次后易触发，建议隔一段时间再试。');
    }
    fail('切换后未回到工作台（可能被站点踢下线，需重新扫码登录）');
  }
  await sleep(1500);

  const after = await pageInfo(cdp);
  const match = !!after.company && after.company.includes(keyword);
  console.log(JSON.stringify({
    ok: match,
    company: after.company,
    uscc: after.uscc,
    grade: after.grade,
    role: checked[0],
    deadline: after.deadline,
    url: after.url,
    previous: before.company || null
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
  const out = args[0] || 'etax-switch-shot.png';
  const cdp = await connect();
  const saved = await cdp.shotFile(out);
  console.log(JSON.stringify({ ok: true, path: saved }, null, 2));
  cdp.close();
}

function usage() {
  console.log(`江苏电子税务局 —— 切换单位 CLI

  node etax-switch.mjs status
  node etax-switch.mjs list [关键词]
  node etax-switch.mjs switch <企业名称关键词> [--role 财务负责人|办税员]
  node etax-switch.mjs js "<expression>"
  node etax-switch.mjs shot out.png`);
}

async function main() {
  const argv = process.argv.slice(2);
  const cmd = argv[0];
  const rest = argv.slice(1);
  switch (cmd) {
    case 'status': return cmdStatus();
    case 'list': return cmdList(rest);
    case 'switch': return cmdSwitch(rest);
    case 'js': return cmdJs(rest);
    case 'shot': return cmdShot(rest);
    default: usage(); process.exit(cmd ? 1 : 0);
  }
}

main().catch((e) => fail(e.message));
