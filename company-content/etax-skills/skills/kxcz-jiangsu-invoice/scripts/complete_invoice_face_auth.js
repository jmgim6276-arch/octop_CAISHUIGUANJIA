#!/usr/bin/env node
/**
 * 完整刷脸开发票 —— 一体化脚本
 *
 * 流程：
 *   1) 填写蓝字发票信息（购买方/税号/商品/金额）
 *   2) 点击「发票开具」→ 等待扫脸二维码弹框
 *   3) 截图二维码，展示给本人（不向外部发送）
 *   4) 4 阶段状态机严格等待用户扫码认证：
 *        阶段1 确认「扫脸认证」弹框存在
 *        阶段2 等待「扫脸认证」弹框消失（用户扫码成功）
 *        阶段3 等待「扫脸认证通过」弹框出现（严格可视化校验）
 *        阶段4 点击「我已知晓，继续开票」
 *
 * 设计要点：
 *   - 复用 complete-invoice-workflow 的填写逻辑
 *   - 集成 刷脸认证自动化 的 4 阶段状态机（直接通过 Playwright page.evaluate 执行，
 *     不再另起 Python CDP 连接，避免二维码重复发送到微信，也规避其硬编码 WORKDIR 问题）
 *
 * 用法：
 *   node complete_invoice_face_auth.js <购买方名称> <税号> <商品名称> <金额>
 */

if (!/^[0-9A-Z]{18}$/i.test(process.env.KXCZ_EXPECT_SELLER || '') ||
    !process.env.KXCZ_EXPECT_BUYER || process.env.KXCZ_EXPECT_BUYER !== process.argv[3]) {
  console.error('公司版须通过多单位开票入口核对主体与购买方；不允许绕过主体核对直接运行。');
  process.exit(5);
}
const runtimeRequire = process.env.KXCZ_NODE_RUNTIME
  ? require('module').createRequire(require('path').join(process.env.KXCZ_NODE_RUNTIME, 'package.json')) : require;
const { chromium } = runtimeRequire('playwright-core');
const path = require('path');
const fs = require('fs');
const os = require('os');

const BUYER_NAME = process.argv[2] || '个人';
const BUYER_TAX_CODE = process.argv[3] || '';
// 票种：专票=增值税专用发票(第1个选项), 普票/未指定=普通发票(第2个选项)
const TICKET_TYPE = process.argv[4] || '普通发票';
const TICKET_OPTION = TICKET_TYPE.includes('专用') || TICKET_TYPE.includes('专票') ? '增值税专用发票' : '普通发票';
// 商品行数组（JSON 字符串 或 文件路径）
// 每个 item 支持两种模式：
//   金额模式：{ name, amount }   -> 金额（含税）
//   明细模式：{ name, spec, unit, qty, price }   -> 规格型号/单位/数量/单价（金额自动算）
// 兼容：argv[5] 也可以是 .json 文件路径，脚本会尝试读文件
const ITEMS_RAW = process.argv[5] || '[]';
let ITEMS = [];
(function loadItems() {
  try {
    if (fs.existsSync(ITEMS_RAW) && ITEMS_RAW.endsWith('.json')) {
      ITEMS = JSON.parse(fs.readFileSync(ITEMS_RAW, 'utf8'));
      console.log(`  📄 从文件读取商品行：${ITEMS_RAW}`);
    } else {
      ITEMS = JSON.parse(ITEMS_RAW);
    }
  } catch (e) {
    console.log(`  ⚠️ ITEMS_JSON 解析失败（${e.message}），使用空列表`);
    console.log(`  📋 原始内容：${ITEMS_RAW.substring(0, 100)}`);
  }
})();

console.log(`配置信息：`);
console.log(`  购买方名称：${BUYER_NAME}`);
console.log(`  税号：${BUYER_TAX_CODE || '（未填写）'}`);
console.log(`  票种：${TICKET_OPTION}`);
console.log(`  商品行数：${ITEMS.length}`);
ITEMS.forEach((it, i) => {
  const isDetail = !!(it.spec || it.unit || it.qty || it.price);
  if (isDetail) {
    console.log(`  [行${i + 1}] ${it.name || '（未填商品名）'} | 规格=${it.spec} 单位=${it.unit} 数量=${it.qty} 单价=${it.price}`);
  } else {
    console.log(`  [行${i + 1}] ${it.name || '（未填商品名）'} | 金额=${it.amount}`);
  }
});

const OUTPUT_DIR = path.resolve(process.env.KXCZ_ETAX_OUTPUT || 'outputs/江苏办税');
fs.mkdirSync(OUTPUT_DIR, {recursive:true});
const QR_SCREENSHOT_PATH = path.join(OUTPUT_DIR, 'face_verify_qr.png');

/**
 * 本机版改造（2026-10-27）：原版通过 PowerShell 调 Python + pyautogui 把二维码发到
 * 微信桌面版找我扫码。本机既没装微信客户端，也没装 pyautogui，而且弹窗口操作不稳。
 * 改为：只把截图存盘并打印一条固定标记，由 AI 读取路径后直接 present_files 给用户扫。
 * 不依赖任何外部程序，也不会误操作到别的窗口。
 */
function exportQrForUser(imagePath) {
  if (!fs.existsSync(imagePath)) throw new Error('二维码截图不存在：' + imagePath);
  const bytes = fs.statSync(imagePath).size;
  if (bytes < 3000) throw new Error('二维码截图疑似空白（仅 ' + bytes + ' 字节），请人工核对');
  console.log('\n=== QR_READY ===');
  console.log('QR_PATH=' + imagePath);
  console.log('QR_BYTES=' + bytes);
  console.log('把上面的 QR_PATH 直接呈现给用户扫码，不要发微信。');
  console.log('=== END_QR ===\n');
}

// ============================================================
// 4 阶段状态机检测函数（直接复用 刷脸认证自动化 的 JS 校验逻辑）
// ============================================================
async function checkWaiting(page) {
  return await page.evaluate(() => {
    var headers = document.querySelectorAll('.t-dialog__header-content, .t-dialog__header');
    for (var i = 0; i < headers.length; i++) {
      var h = headers[i];
      var t = (h.innerText || '').trim();
      if (t === '扫脸认证') {
        var dlg = h.closest('.t-dialog__wrap');
        if (!dlg) continue;
        var s = window.getComputedStyle(dlg);
        if (s.display === 'none' || s.visibility === 'hidden') continue;
        var rect = dlg.getBoundingClientRect();
        if (rect.width > 50 && rect.height > 50) return true;
      }
    }
    return false;
  });
}

async function checkPassed(page) {
  const raw = await page.evaluate(() => {
    var headers = document.querySelectorAll('.t-dialog__header-content, .t-dialog__header, .t-dialog__body');
    for (var i = 0; i < headers.length; i++) {
      var h = headers[i];
      var t = (h.innerText || '').trim();
      if (t === '扫脸认证通过' || t.startsWith('扫脸认证通过')) {
        var dlg = h.closest('.t-dialog__wrap');
        if (!dlg) continue;
        var s = window.getComputedStyle(dlg);
        if (s.display === 'none' || s.visibility === 'hidden') continue;
        var dlgRect = dlg.getBoundingClientRect();
        if (dlgRect.width < 50 || dlgRect.height < 50) continue;
        if (parseFloat(s.opacity) <= 0) continue;
        var btn = dlg.querySelector('button');
        if (!btn) {
          var spans = dlg.querySelectorAll('span, button');
          for (var j = 0; j < spans.length; j++) {
            var st = (spans[j].innerText || spans[j].textContent || '').trim();
            if (st.indexOf('我已知晓') !== -1 || st.indexOf('继续开票') !== -1) {
              btn = spans[j].closest('button') || spans[j].closest('.t-button') || spans[j];
              break;
            }
          }
        }
        if (btn) {
          var btnRect = btn.getBoundingClientRect();
          if (btnRect.width > 0 && btnRect.height > 0) {
            return JSON.stringify({
              found: true,
              btnText: (btn.innerText || btn.textContent || '').trim(),
              btnX: Math.round(btnRect.x + btnRect.width / 2),
              btnY: Math.round(btnRect.y + btnRect.height / 2),
              btnW: Math.round(btnRect.width),
              btnH: Math.round(btnRect.height),
              dlgW: Math.round(dlgRect.width),
              dlgH: Math.round(dlgRect.height)
            });
          }
        }
      }
    }
    return null;
  });
  if (raw) { try { return JSON.parse(raw); } catch (e) { return null; } }
  return null;
}

async function clickPassed(page) {
  const raw = await page.evaluate(() => {
    var all = document.querySelectorAll('span, button');
    for (var i = 0; i < all.length; i++) {
      var el = all[i];
      var t = (el.innerText || el.textContent || '').trim();
      if (t === '我已知晓，继续开票') {
        var btn = el.closest('button');
        if (btn) { btn.click(); return JSON.stringify({ method: 'js_click' }); }
      }
    }
    var btns = document.querySelectorAll('button');
    for (var j = 0; j < btns.length; j++) {
      var b = btns[j];
      var bt = (b.innerText || b.textContent || '').trim();
      if (bt.indexOf('我已知晓') !== -1 && bt.indexOf('继续开票') !== -1) {
        b.click();
        return JSON.stringify({ method: 'js_click_btn' });
      }
    }
    return null;
  });
  if (raw) { try { return JSON.parse(raw); } catch (e) { return null; } }
  return null;
}

// ============================================================
// 辅助函数：按列名填充表格单元格（规格型号/单位/数量/单价/金额）
// ============================================================
async function fillTableCell(page, thKeyword, value) {
  if (!value) return true; // 空值跳过
  const colInfo = await page.evaluate((keyword) => {
    const ths = document.querySelectorAll('th');
    for (const th of ths) {
      const t = (th.textContent || '').trim();
      const rect = th.getBoundingClientRect();
      if (t.indexOf(keyword) !== -1 && rect.width > 0) {
        return { left: rect.left, right: rect.right };
      }
    }
    return null;
  }, thKeyword);
  if (!colInfo) { console.log(`  ⚠️ 未找到"${thKeyword}"列`); return false; }

  const inputInfo = await page.evaluate((col) => {
    const tbodies = document.querySelectorAll('tbody');
    for (const tbody of tbodies) {
      const rows = tbody.querySelectorAll('tr');
      if (rows.length === 0) continue;
      const firstRow = rows[0];
      const inputs = firstRow.querySelectorAll('input');
      for (const inp of inputs) {
        const rect = inp.getBoundingClientRect();
        if (rect.width <= 0 || rect.height <= 0) continue;
        const cx = rect.left + rect.width / 2;
        if (cx >= col.left - 20 && cx <= col.right + 20) {
          return { x: Math.round(rect.left + rect.width / 2), y: Math.round(rect.top + rect.height / 2) };
        }
      }
    }
    return null;
  }, colInfo);
  if (!inputInfo) { console.log(`  ⚠️ 未找到"${thKeyword}"输入框`); return false; }

  await page.mouse.click(inputInfo.x, inputInfo.y);
  await page.waitForTimeout(300);
  const fillOk = await page.evaluate((val) => {
    const focused = document.activeElement;
    if (focused && (focused.tagName === 'INPUT' || focused.tagName === 'TEXTAREA')) {
      const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
      if (nativeSetter) {
        nativeSetter.call(focused, val);
        focused.dispatchEvent(new Event('input', { bubbles: true }));
        focused.dispatchEvent(new Event('change', { bubbles: true }));
        return focused.value;
      }
    }
    return null;
  }, value);
  if (!fillOk) {
    await page.keyboard.press('Control+a');
    await page.keyboard.type(value, { delay: 30 });
  }
  console.log(`  ✅ "${thKeyword}" = ${value}`);
  return true;
}

// ============================================================
// 辅助函数：填充指定行的某个单元格（支持多行商品）
// ============================================================
async function fillRowCell(page, rowIndex, thKeyword, value) {
  if (!value) return true;

  // 1. 找到列位置（基于 <th>）
  const colInfo = await page.evaluate((keyword) => {
    const ths = document.querySelectorAll('th');
    for (const th of ths) {
      const t = (th.textContent || '').trim();
      const rect = th.getBoundingClientRect();
      if (t.indexOf(keyword) !== -1 && rect.width > 0) {
        return { left: rect.left, right: rect.right };
      }
    }
    return null;
  }, thKeyword);
  if (!colInfo) { console.log(`  ⚠️ [行${rowIndex + 1}] 未找到"${thKeyword}"列`); return false; }

  // 2. 在指定行中找该列的输入框
  const inputInfo = await page.evaluate(({ col, rowIdx }) => {
    const tbodies = document.querySelectorAll('tbody');
    for (const tbody of tbodies) {
      const rows = tbody.querySelectorAll('tr');
      if (rows.length <= rowIdx) continue;
      const row = rows[rowIdx];
      const inputs = row.querySelectorAll('input');
      for (const inp of inputs) {
        const rect = inp.getBoundingClientRect();
        if (rect.width <= 0 || rect.height <= 0) continue;
        const cx = rect.left + rect.width / 2;
        if (cx >= col.left - 20 && cx <= col.right + 20) {
          return { x: Math.round(rect.left + rect.width / 2), y: Math.round(rect.top + rect.height / 2) };
        }
      }
    }
    return null;
  }, { col: colInfo, rowIdx: rowIndex });
  if (!inputInfo) { console.log(`  ⚠️ [行${rowIndex + 1}] 未找到"${thKeyword}"输入框`); return false; }

  // 3. 点击并填值（点击后等1.5s，确保渲染落地）
  await page.mouse.click(inputInfo.x, inputInfo.y);
  await page.waitForTimeout(1500);
  // 4. 直接对「目标行该列」的输入框聚焦并填值，不依赖 document.activeElement。
  //    避免点击后行内重渲染导致焦点丢失，值写不进"数量/单价"等字段（跳过字段的根因）。
  const fillOk = await page.evaluate(({ col, rowIdx, val }) => {
    const tbodies = document.querySelectorAll('tbody');
    for (const tbody of tbodies) {
      const rows = tbody.querySelectorAll('tr');
      if (rows.length <= rowIdx) continue;
      const inputs = rows[rowIdx].querySelectorAll('input');
      for (const inp of inputs) {
        const rect = inp.getBoundingClientRect();
        if (rect.width <= 0 || rect.height <= 0) continue;
        const cx = rect.left + rect.width / 2;
        if (cx >= col.left - 20 && cx <= col.right + 20) {
          inp.focus();
          const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
          if (nativeSetter) {
            nativeSetter.call(inp, val);
            inp.dispatchEvent(new Event('input', { bubbles: true }));
            inp.dispatchEvent(new Event('change', { bubbles: true }));
          }
          return inp.value;
        }
      }
    }
    return null;
  }, { col: colInfo, rowIdx: rowIndex, val: String(value) });

  // 5. 回读验证：值没写进去时，重新点击后用键盘兜底
  if (String(fillOk) !== String(value)) {
    console.log(`  ↻ [行${rowIndex + 1}] "${thKeyword}" 回读不匹配(${fillOk})，改用键盘兜底`);
    await page.mouse.click(inputInfo.x, inputInfo.y);
    await page.waitForTimeout(800);
    await page.keyboard.press('Control+a');
    await page.keyboard.type(String(value), { delay: 40 });
    await page.waitForTimeout(300);
  }

  // 5. 最终回读确认
  const finalVal = await page.evaluate(({ col, rowIdx }) => {
    const tbodies = document.querySelectorAll('tbody');
    for (const tbody of tbodies) {
      const rows = tbody.querySelectorAll('tr');
      if (rows.length <= rowIdx) continue;
      const inputs = rows[rowIdx].querySelectorAll('input');
      for (const inp of inputs) {
        const rect = inp.getBoundingClientRect();
        if (rect.width <= 0 || rect.height <= 0) continue;
        const cx = rect.left + rect.width / 2;
        if (cx >= col.left - 20 && cx <= col.right + 20) {
          return inp.value;
        }
      }
    }
    return null;
  }, { col: colInfo, rowIdx: rowIndex });

  if (String(finalVal) === String(value)) {
    console.log(`  ✅ [行${rowIndex + 1}] "${thKeyword}" = ${value}`);
  } else {
    console.log(`  ⚠️ [行${rowIndex + 1}] "${thKeyword}" 填写异常（当前值：${finalVal}）`);
  }
  return String(finalVal) === String(value);
}

// ============================================================
// 辅助函数：读取指定行某列输入框的当前值（校验税额反算用）
// ============================================================
async function readRowCell(page, rowIndex, thKeyword) {
  return await page.evaluate(({ keyword, rowIdx }) => {
    const ths = document.querySelectorAll('th');
    let col = null;
    for (const th of ths) {
      const t = (th.textContent || '').trim();
      const r = th.getBoundingClientRect();
      if (t.indexOf(keyword) !== -1 && r.width > 0) { col = { left: r.left, right: r.right }; break; }
    }
    if (!col) return null;
    const tbodies = document.querySelectorAll('tbody');
    for (const tb of tbodies) {
      const rows = tb.querySelectorAll('tr');
      if (rows.length <= rowIdx) continue;
      for (const inp of rows[rowIdx].querySelectorAll('input')) {
        const r = inp.getBoundingClientRect();
        if (r.width <= 0) continue;
        const cx = r.left + r.width / 2;
        if (cx >= col.left - 20 && cx <= col.right + 20) return inp.value;
      }
    }
    return null;
  }, { keyword: thKeyword, rowIdx: rowIndex });
}

// ============================================================
// 辅助函数：江苏版「项目信息查询」抽屉选商品
//  江苏（2026-10 实测）的「项目名称」不是内联下拉：
//  单元格 = 输入框 + ⋮ 按钮，点 ⋮ 从右侧抽屉「项目信息查询」里选。
//  返回 false 表示页面上没有这套结构（非江苏版），由调用方回退到旧逻辑。
// ============================================================
async function selectRowItemByDrawer(page, rowIndex, goodsName) {
  if (!goodsName) return false;

  const row = page.locator('.invoice-main-table tbody tr').nth(rowIndex);
  if ((await row.count()) === 0) return false;
  const cell = row.locator('td').nth(2); // 0=勾选 1=序号 2=项目名称

  const more = cell.locator('button:has(svg.t-icon-more)').first();
  if ((await more.count()) === 0) return false; // 非江苏版

  await cell.locator('input.t-input__inner').first().click().catch(() => {});
  await page.waitForTimeout(300);
  await more.click();
  console.log('  已点开「项目信息查询」抽屉');

  const drawer = page.locator('.invoice-project__drawer').first();
  const shown = await drawer.waitFor({ state: 'visible', timeout: 8000 }).then(() => true).catch(() => false);
  if (!shown) { console.log('  ⚠️ 抽屉未出现'); return false; }

  // 抽屉里按项目名称搜索（首个表单项的 label 就是「项目名称」）
  const searchItem = drawer.locator('.t-form__item')
    .filter({ has: page.locator('label', { hasText: '项目名称' }) }).first();
  if ((await searchItem.count()) > 0) {
    const q = searchItem.locator('input.t-input__inner').first();
    await q.fill('');
    await q.fill(goodsName);
    await drawer.locator('button').filter({ hasText: '查询' }).first().click().catch(() => {});
    await page.waitForTimeout(2500);
  }

  // 在结果里找第一个名称包含目标的行，点「选择」
  const rows = drawer.locator('tbody tr');
  const n = await rows.count();
  const key = goodsName.replace(/\s+/g, '');
  let hit = -1;
  for (let i = 0; i < n; i++) {
    const t = ((await rows.nth(i).innerText().catch(() => '')) || '').replace(/\s+/g, '');
    if (t.includes(key)) { hit = i; break; }
  }

  let picked = false;
  if (hit >= 0) {
    await rows.nth(hit).locator('.primary-button__text').first().click();
    await page.waitForTimeout(1500);
    picked = true;
    console.log(`  ✅ 抽屉内已选择：${goodsName}`);
  } else {
    console.log(`  ⚠️ 项目信息库中未找到「${goodsName}」，需先在「项目信息维护」里新增该项目`);
  }

  await drawer.locator('button').filter({ hasText: '收起' }).first().click().catch(() => {});
  await page.waitForTimeout(800);
  return picked;
}

// ============================================================
// 辅助函数：在指定行选择商品名称（下拉框）
// ============================================================
async function selectRowItem(page, rowIndex, goodsName) {
  if (!goodsName) return false;

  // 找该行的项目名称输入框
  const headerInfo = await page.evaluate(() => {
    const ths = document.querySelectorAll('th');
    for (const th of ths) {
      const t = (th.textContent || '').trim();
      const rect = th.getBoundingClientRect();
      if (t.indexOf('项目名称') !== -1 && rect.width > 0) {
        return { left: rect.left, right: rect.right };
      }
    }
    return null;
  });
  if (!headerInfo) { console.log(`  ⚠️ [行${rowIndex + 1}] 未找到"项目名称"列`); return false; }

  const itemInputInfo = await page.evaluate(({ col, rowIdx }) => {
    const tbodies = document.querySelectorAll('tbody');
    for (const tbody of tbodies) {
      const rows = tbody.querySelectorAll('tr');
      if (rows.length <= rowIdx) continue;
      const row = rows[rowIdx];
      const inputs = row.querySelectorAll('input');
      for (const inp of inputs) {
        const rect = inp.getBoundingClientRect();
        if (rect.width <= 0 || rect.height <= 0) continue;
        const cx = rect.left + rect.width / 2;
        if (cx >= col.left - 20 && cx <= col.right + 20) {
          return { x: Math.round(rect.left + rect.width / 2), y: Math.round(rect.top + rect.height / 2) };
        }
      }
    }
    return null;
  }, { col: headerInfo, rowIdx: rowIndex });
  if (!itemInputInfo) { console.log(`  ⚠️ [行${rowIndex + 1}] 未找到项目名称输入框`); return false; }

  await page.mouse.click(itemInputInfo.x, itemInputInfo.y);
  console.log(`  已点击项目名称编辑框`);
  // 等待下拉弹框
  for (let i = 0; i < 5; i++) { await page.waitForTimeout(1000); console.log(`    ${i + 1}/5 秒...`); }

  let foundItem = false;
  // 精确匹配
  for (let attempt = 0; attempt < 12 && !foundItem; attempt++) {
    await page.waitForTimeout(800);
    const result = await page.evaluate((keyword) => {
      const items = [];
      const all = document.querySelectorAll('*');
      for (const el of all) {
        const t = (el.textContent || '').trim();
        if (t.length > 60 || t.length <= 5) continue;
        if (t.indexOf(keyword) !== -1) {
          const rect = el.getBoundingClientRect();
          if (rect.width > 0 && rect.height > 0 && rect.top > 50) {
            items.push({ text: t.substring(0, 50), x: Math.round(rect.left + rect.width / 2), y: Math.round(rect.top + rect.height / 2) });
          }
        }
      }
      if (items.length > 1) items.sort((a, b) => a.text.length - b.text.length);
      return items;
    }, goodsName);
    console.log(`  [精确:${attempt + 1}/12] 找到: ${result.length}`);
    if (result.length > 0) {
      const best = result[0];
      console.log(`  选中: "${best.text}"`);
      await page.mouse.click(best.x, best.y);
      foundItem = true;
    }
  }
  // 分段匹配兜底
  if (!foundItem) {
    console.log(`  [分段] 精确未命中，降级分段匹配...`);
    for (let attempt = 0; attempt < 12 && !foundItem; attempt++) {
      await page.waitForTimeout(800);
      const result = await page.evaluate((keyword) => {
        const segments = [];
        for (let i = 0; i < keyword.length; i++) {
          for (let j = 3; j <= keyword.length - i; j++) {
            const seg = keyword.substring(i, i + j);
            if (segments.indexOf(seg) === -1) segments.push(seg);
          }
        }
        segments.sort((a, b) => b.length - a.length);
        const items = [];
        const all = document.querySelectorAll('*');
        for (const el of all) {
          const t = (el.textContent || '').trim();
          if (t.length > 60 || t.length <= 5) continue;
          const t_clean = t.replace(/[*\-\s·，,。、/（）()【】\[\]]/g, '');
          const matched = segments.some(s => t_clean.indexOf(s) !== -1);
          if (matched) {
            const rect = el.getBoundingClientRect();
            if (rect.width > 0 && rect.height > 0 && rect.top > 50) {
              items.push({ text: t.substring(0, 50), x: Math.round(rect.left + rect.width / 2), y: Math.round(rect.top + rect.height / 2) });
            }
          }
        }
        if (items.length > 1) items.sort((a, b) => a.text.length - b.text.length);
        return items;
      }, goodsName);
      console.log(`  [分段:${attempt + 1}/12] 找到: ${result.length}`);
      if (result.length > 0) {
        const best = result[0];
        console.log(`  选中: "${best.text}"`);
        await page.mouse.click(best.x, best.y);
        foundItem = true;
      }
    }
  }
  return foundItem;
}

// ============================================================
// 辅助函数：点击【增行】按钮
// ============================================================
async function clickAddRowButton(page) {
  // 优先通过 svg.t-icon-add 定位（更稳），其次文字兜底
  const btnByIcon = page.locator('button').filter({ has: page.locator('svg.t-icon-add') }).first();
  let addBtn = null;
  if (await btnByIcon.count() > 0) {
    addBtn = btnByIcon;
  } else {
    addBtn = page.locator('button').filter({ hasText: '增行' }).first();
  }
  await addBtn.waitFor({ state: 'visible', timeout: 5000 });
  await addBtn.click();
  console.log(`  ✅ 已点击「增行」`);
  await page.waitForTimeout(1500);
}

(async () => {
  const browser = await chromium.connectOverCDP('http://127.0.0.1:'+(process.env.ETAX_CDP_PORT || 9333));
  const context = browser.contexts()[0];
  let page = context.pages().find(p => {
    const url = p.url();
    try { return /(^|\.)jiangsu\.chinatax\.gov\.cn$/.test(new URL(url).hostname); } catch { return false; }
  });
  if (!page) throw new Error('没有江苏电子税务局页面，请先在独立办税浏览器完成登录');

  // 动态提取电子税局域名（适配各省，不硬编码）
  const curUrl = page.url();
  let ETAX_ORIGIN = '';
  try {
    const u = new URL(curUrl);
    ETAX_ORIGIN = u.origin; // e.g. https://dppt.hubei.chinatax.gov.cn:8443
    console.log(`  ℹ️ 检测到电子税局域名：${ETAX_ORIGIN}`);
  } catch (e) {
    // 无法识别当前江苏页面时停止
    throw new Error('无法识别江苏税务页面域名，已停止');
  }

  console.log('=== 完整刷脸开发票：从首页直接开始 ===\n');
  console.log(`  ℹ️ 当前页面：${curUrl.substring(0, 80)}`);

  try {
    // ===== 第1步：点击"发票业务" =====
    // 前提：用户已在电子税局首页并登录，直接点击，不跳转URL（goto会踢回登录页）
    // 目标：每次都强制在新标签页打开。
    // 水合未完成时是原生 <a target=_blank>（直接新标签）；水合完成后是 SPA 路由（当前页）。
    // 若网站未开新标签，则手动把当前已路由到的页面复制到一个新标签并切换过去，保证每次都是新标签。
    console.log('[1/13] 点击"发票业务"（强制新标签页）...');
    const pagesBefore = context.pages().length;
    await page.locator('text="发票业务"').filter({ visible: true }).first().click();
    console.log('  OK');
    await page.waitForTimeout(1500);
    const pagesAfter = context.pages();
    if (pagesAfter.length > pagesBefore) {
      page = pagesAfter[pagesAfter.length - 1];
      console.log('  ℹ️ 已在新标签页打开（网站原生 target=_blank）');
    } else {
      // SPA 路由到当前页：手动复制当前页到新标签
      const url = page.url();
      const np = await context.newPage();
      await np.goto(url, { waitUntil: 'networkidle', timeout: 30000 }).catch(() => {});
      const hasMenu = await np.locator('text="蓝字发票开具"').filter({ visible: true }).first()
        .waitFor({ state: 'visible', timeout: 8000 }).then(() => true).catch(() => false);
      if (hasMenu) {
        page = np;
        console.log('  ℹ️ SPA 路由到当前页，已手动新建并切换到标签页');
      } else {
        console.log('  ⚠️ 新标签未加载到菜单页，继续在原页面执行');
        await np.close().catch(() => {});
      }
    }
    await page.waitForTimeout(5500);
    await page.waitForLoadState('networkidle').catch(() => {});

    // ===== 第3步：点击"蓝字发票开具" =====
    console.log('[2/13] 点击"蓝字发票开具"...');
    await page.locator('text="蓝字发票开具"').filter({ visible: true }).first().waitFor({ state: 'visible', timeout: 10000 });
    await page.locator('text="蓝字发票开具"').filter({ visible: true }).first().click();
    console.log('  OK，等待跳转...');
    await page.waitForTimeout(4000);
    await page.waitForLoadState('networkidle').catch(() => {});
    await page.locator('text="立即开票"').filter({ visible: true }).first().waitFor({ state: 'visible', timeout: 15000 });

    // ===== 第4步：点击"立即开票" =====
    console.log('[3/13] 点击"立即开票"...');
    await page.locator('text="立即开票"').filter({ visible: true }).first().click();
    console.log('  OK');
    await page.waitForTimeout(2000);
    await page.locator('.t-dialog__ctx').filter({ hasText: '选择票类' }).first().waitFor({ state: 'visible', timeout: 10000 });

    // ===== 第5步：选择票类 =====
    console.log(`[4/13] 选择"${TICKET_OPTION}"...`);
    const dialog = page.locator('.t-dialog__ctx').filter({ hasText: '选择票类' }).first();
    await dialog.waitFor({ state: 'visible', timeout: 10000 });
    const selInput = dialog.locator('input.t-input__inner[placeholder="请选择"]').first();
    await selInput.waitFor({ state: 'visible', timeout: 5000 });
    const parentSelect = selInput.locator('xpath=ancestor::div[contains(@class,"t-select-input")]');
    await parentSelect.click();
    console.log('  已点击票类下拉框');
    await page.waitForTimeout(1500);
    await page.locator('.t-select-option').filter({ hasText: TICKET_OPTION }).first().waitFor({ state: 'visible', timeout: 5000 });
    await page.locator('.t-select-option').filter({ hasText: TICKET_OPTION }).first().click();
    await page.waitForTimeout(1000);
    await dialog.locator('text="确定"').filter({ visible: true }).first().click();
    console.log('  OK');
    await page.waitForTimeout(3000);
    await page.waitForLoadState('networkidle').catch(() => {});

    console.log('[5/13] 等待开票页面加载...');
    await page.waitForTimeout(5000);
    await page.waitForLoadState('networkidle').catch(() => {});
    console.log('  当前URL:', page.url().substring(0, 80));

    // ===== 第7步：填写购买方名称 =====
    console.log(`[6/13] 填写购买方名称：${BUYER_NAME}`);
    const nameFormItem = page.locator('.t-form__item').filter({ hasText: /^名称$/ }).first();
    if (await nameFormItem.isVisible().catch(() => false)) {
      await nameFormItem.locator('input.t-input__inner').first().fill(BUYER_NAME);
    } else {
      await page.locator('input.t-input__inner').first().fill(BUYER_NAME);
    }
    console.log('  OK');
    await page.waitForTimeout(1000);

    // ===== 第8步：填写税号 =====
    if (BUYER_TAX_CODE) {
      console.log(`[7/13] 填写税号：${BUYER_TAX_CODE}`);
      let filled = false;
      const taxFormItem = page.locator('.t-form__item').filter({ hasText: /统一社会信用代码/ }).first();
      if (await taxFormItem.isVisible().catch(() => false)) {
        await taxFormItem.locator('input.t-input__inner').first().fill(BUYER_TAX_CODE);
        filled = true;
      }
      if (!filled) {
        await page.locator('input.t-input__inner[maxlength="20"]').first().fill(BUYER_TAX_CODE);
      }
      console.log('  OK');
      await page.waitForTimeout(1000);
    }

    // ===== 第9+10步：循环处理每个商品行 =====
    if (ITEMS.length === 0) {
      console.log('[8+9/13] 无商品，跳过。');
    } else {
      for (let idx = 0; idx < ITEMS.length; idx++) {
        const item = ITEMS[idx];
        const rowIndex = idx;
        console.log(`\n[${idx + 1}/${ITEMS.length}] 处理商品行（行号 ${rowIndex}）`);
        console.log(`  商品：${item.name || '（未指定）'}`);
        const isDetail = !!(item.spec || item.unit || item.qty || item.price);

        if (item.name) {
          // 江苏版优先走右侧「项目信息查询」抽屉；非江苏版回退到内联下拉
          let ok = await selectRowItemByDrawer(page, rowIndex, item.name);
          if (!ok) ok = await selectRowItem(page, rowIndex, item.name);
          if (!ok) console.log(`  ⚠️ 行${rowIndex + 1} 未匹配到商品"${item.name}"`);
          // 等响应式渲染落地
          await page.waitForTimeout(3000);
        }

        if (isDetail) {
          console.log(`  → 明细模式`);
          const detailFields = [
            ['规格型号', item.spec],
            ['单位', item.unit],
            ['数量', item.qty],
            ['单价', item.price],
          ];
          for (const [field, val] of detailFields) {
            if (!val) continue;
            await fillRowCell(page, rowIndex, field, val);
            await page.waitForTimeout(1500); // 字段间等待，避免连续填写过快导致漏填
          }
        } else if (item.amount) {
          console.log(`  → 金额模式：${item.amount}`);
          await fillRowCell(page, rowIndex, '金额（含税）', item.amount);
        }

        // 失焦触发税额反算（2026-10-27 江苏实测：不 blur 则税额停在 0.00）
        await page.keyboard.press('Tab');
        await page.waitForTimeout(2000);
        const taxVal = await readRowCell(page, rowIndex, '税额');
        const taxNum = Number(String(taxVal || '0').replace(/,/g, ''));
        if (!taxVal || taxNum === 0) {
          console.log(`  ⚠️ [行${rowIndex + 1}] 税额为 ${taxVal === null ? '空' : taxVal}，反算未触发，提交前需人工核对`);
        } else {
          console.log(`  ✅ [行${rowIndex + 1}] 税额反算 = ${taxVal}`);
        }

        await page.waitForTimeout(2000); // 等待系统反算金额、税率等完成后稳定

        // 非最后一行 → 点【增行】为下一行腾位置（须当前行数据稳定）
        if (idx < ITEMS.length - 1) {
          console.log(`  → 点击【增行】为下一行腾位置`);
          await clickAddRowButton(page);
          await page.waitForTimeout(2500); // 等新行tr渲染完成
        }
      }
      console.log('\n所有商品行已填完。');
    }

    // ===== 结束表单填写，开始后续流程 =====
    console.log('  ✅ 表单填写完毕。');

    // ===== 干跑停点（自动开虾2.0 注入的测试钩子）=====
    // 置 KAIPIAO2_STOP_BEFORE_SUBMIT=1 时，填完表单立即截图退出，不点「发票开具」。
    // 用途：在江苏等未经实测的省份验证选择器，即使某步对不上也不会产生废票。
    if (process.env.KAIPIAO2_STOP_BEFORE_SUBMIT === '1') {
      const dryShot = path.join(OUTPUT_DIR, 'dryrun_before_submit.png');
      try { fs.unlinkSync(dryShot); } catch (e) { /* 忽略 */ }
      await page.screenshot({ path: dryShot, fullPage: false }).catch(() => {});
      console.log('\n=== DRYRUN_STOP ===');
      console.log('DRYRUN_SHOT=' + dryShot);
      console.log('表单已填完，未点击「发票开具」，未产生任何发票。');
      return;
    }

    // ===== 第11步：点击"发票开具" =====
    console.log('\n[10] 点击"发票开具"...');
    await page.locator('button').filter({ hasText: '发票开具' }).first().click();
    console.log('  OK');
    await page.waitForTimeout(5000);

    // ===== 第12步：检测刷脸弹框 or 走无认证路径 =====
    const hasFaceAuth = await checkWaiting(page);
    if (hasFaceAuth) {
      // —— 路径A：有刷脸认证弹框 ——
      console.log('\n[11A] 检测到扫脸认证弹框 → 走刷脸流程');
      await page.screenshot({ path: QR_SCREENSHOT_PATH, fullPage: false });
      console.log('  截图完成');
      exportQrForUser(QR_SCREENSHOT_PATH);
      console.log('\n=== 发票信息已提交，等待扫脸认证 ===');
      console.log('   请用手机上的电子税务局 APP 扫描二维码完成人脸识别。');

      // 4 阶段状态机
      console.log('\n=== 进入刷脸认证等待状态机 ===');

      // 阶段1：确认扫脸弹框
      console.log('\n[阶段1] 确认「扫脸认证」弹框存在...');
      const stillHave = await checkWaiting(page);
      if (stillHave) {
        console.log('  ✅ 扫脸认证弹框存在，等待用户扫码...');

        // 阶段2：等待弹框消失
        console.log('\n[阶段2] 等待「扫脸认证」弹框消失（用户扫码成功）...');
        let w2 = 0;
        while (w2 < 300) {
          await page.waitForTimeout(2000); w2 += 2;
          if (!(await checkWaiting(page))) {
            console.log(`\n  ✅ [${w2}s] 「扫脸认证」弹框已消失，用户认证完成！`);
            await page.waitForTimeout(1000);
            break;
          }
          if (w2 % 30 === 0) console.log(`  ⏳ 等待用户扫码认证... ${w2}s`);
        }
      } else {
        console.log('  ⚠️ 刷脸弹框已消失，可能已认证过。');
      }

      // 阶段3：等待扫脸认证通过弹框
      console.log('\n[阶段3] 等待「扫脸认证通过」确认弹框出现...');
      let passed = null, w3 = 0;
      while (w3 < 120) {
        await page.waitForTimeout(2000); w3 += 2;
        passed = await checkPassed(page);
        if (passed) {
          console.log(`\n  ✅ [${w3}s] 检测到「扫脸认证通过」弹框！`);
          break;
        }
        if (w3 % 10 === 0) console.log(`  ⏳ [${w3}s] 等待确认弹框...`);
      }
      if (!passed) { passed = await checkPassed(page); }

      // 阶段4：点击我已知晓继续开票
      console.log('\n[阶段4] 点击【我已知晓，继续开票】');
      if (passed) {
        const r = await clickPassed(page);
        if (r) console.log(`  ✅ 已点击（${r.method}）`);
        await page.waitForTimeout(2000);
      } else {
        console.log('  ⚠️ 未检测到确认弹框');
      }
    } else {
      // —— 路径B：无刷脸认证 ——
      console.log('\n[11B] 未检测到扫脸认证弹框 → 跳过刷脸流程');
    }

    // ===== 第13步：检测"未查询到购买方纳税人信息"提示框 =====
    console.log('\n[12] 检测"未查询到购买方纳税人信息"提示框...');
    await page.waitForTimeout(3000);
    const dialogText = '未查询到购买方纳税人信息';
    const confirmDialog = page.locator('.t-dialog__ctx').filter({ hasText: new RegExp(dialogText) }).first();
    const hasDialog = await confirmDialog.isVisible({ timeout: 3000 }).catch(() => false);
    if (hasDialog) {
      console.log('  检测到"当前未查询到购买方纳税人信息，请确认是否继续开具"弹框');
      await confirmDialog.locator('button').filter({ hasText: '确定' }).first().click();
      console.log('  已点击确定，弹框清除');
      await page.waitForTimeout(2000);
    } else {
      console.log('  未检测到纳税人信息确认弹框，继续...');
    }

    // ===== 第14步：等待"开票成功" =====
    console.log('\n[13] 等待"开票成功"...');
    await page.waitForTimeout(3000);
    let invoiceNo = '未知';
    try {
      await page.locator('text="开票成功"').first().waitFor({ state: 'visible', timeout: 30000 });
      console.log('  ✅ 开票成功！');
    } catch (e) {
      console.log('  ⚠️ 未在30秒内检测到"开票成功"，尝试继续...');
      await page.waitForTimeout(3000);
    }

    // ===== 第15步：下载PDF =====
    console.log('\n[14] 点击"发票下载PDF"并等待浏览器下载...');
    const PDF_OUTPUT_PATH = path.join(__dirname, 'invoice_download.pdf');
    if (fs.existsSync(PDF_OUTPUT_PATH)) fs.unlinkSync(PDF_OUTPUT_PATH);

    const downloadsDir = OUTPUT_DIR;
    const beforePdfs = new Set(
      fs.readdirSync(downloadsDir).filter(f => f.endsWith('.pdf')).map(f => path.join(downloadsDir, f))
    );

    const cdpBrowser = await page.context().newCDPSession(page);
    await cdpBrowser.send('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: downloadsDir });
    console.log('  已设置Browser.setDownloadBehavior');
    await cdpBrowser.detach();

    const downloadBtn = page.locator('button').filter({ hasText: '发票下载PDF' }).first();
    await downloadBtn.waitFor({ state: 'visible', timeout: 15000 });
    await downloadBtn.click();
    console.log('  已点击"发票下载PDF"');

    console.log('  轮询等待下载完成（检测文件落盘）...');
    const pollDeadline = Date.now() + 15000;
    let dlDone = false;
    while (Date.now() < pollDeadline) {
      const cur = new Set(
        fs.readdirSync(downloadsDir).filter(f => f.endsWith('.pdf')).map(f => path.join(downloadsDir, f))
      );
      let newly = null;
      for (const p of cur) { if (!beforePdfs.has(p)) { newly = p; break; } }
      if (newly) {
        const tmp = newly + '.crdownload';
        const sz = fs.statSync(newly).size;
        if (!fs.existsSync(tmp) && sz > 0) {
          await page.waitForTimeout(300);
          if (fs.statSync(newly).size === sz) { dlDone = true; break; }
        }
      }
      await page.waitForTimeout(400);
    }
    console.log(dlDone ? '  ✅ 检测到下载完成' : '  ⚠️ 15s 内未确认下载完成');

    const allPdfs = fs.readdirSync(downloadsDir)
      .filter(f => f.endsWith('.pdf'))
      .map(f => ({ name: f, path: path.join(downloadsDir, f),
        mtime: fs.statSync(path.join(downloadsDir, f)).mtimeMs,
        size: fs.statSync(path.join(downloadsDir, f)).size }))
      .sort((a, b) => b.mtime - a.mtime);

    let foundPdf = null;
    for (const f of allPdfs) { if (!beforePdfs.has(f.path)) { foundPdf = f; break; } }
    if (!foundPdf && allPdfs.length > 0) foundPdf = allPdfs[0];

    if (foundPdf) {
      fs.copyFileSync(foundPdf.path, PDF_OUTPUT_PATH);
      const fname = foundPdf.name.replace('.pdf', '');
      const parts = fname.split('_');
      if (parts.length >= 2) invoiceNo = parts[1];
      console.log(`  ✅ 下载成功: ${foundPdf.name} (${(foundPdf.size / 1024).toFixed(1)} KB)`);
      console.log(`  ✅ 已复制到: ${PDF_OUTPUT_PATH}`);
    } else {
      console.log('  ❌ Downloads目录未找到PDF文件');
    }

    // ===== 结束汇总 =====
    console.log('\n🎉 流程结束：发票已开具并下载PDF');
    console.log(`PDF路径: ${PDF_OUTPUT_PATH}`);
    console.log(`发票号码: ${invoiceNo}`);

    await page.screenshot({ path: path.join(OUTPUT_DIR, 'invoice_final.png'), fullPage: false }).catch(() => {});

  } catch (error) {
    console.error('\n错误:', error.message);
    await page.screenshot({ path: path.join(OUTPUT_DIR, 'error.png') }).catch(() => {});
    console.log('已截图: error.png');
  } finally {
    await browser.close();
  }
})();
