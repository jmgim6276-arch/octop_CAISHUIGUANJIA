/**
 * 步骤 10：生成内部利润表（平台无关入口）
 *
 * 用法：node scripts/10_build_pnl.js [--config ./pnl.config.json]
 *
 * 前置：适配器已把标准模型写入 cfg.workDir（std_orders.json / std_settlements.json / …）
 *       —— 抖店：node scripts/adapters/doudian/02_harvest_orders.js 等
 *       —— 其他平台：node scripts/adapters/file-import/import.js --file <导出文件> --mapping <模板>
 *
 * 产出（落在 cfg.outDir）：
 *   · 主文件（6 张）：内部利润表 / 商品级结算表 / 供应商结算汇总 / 结算明细 / 费用账单明细 / 数据口径说明
 *   · 备查文件（若干张）：主数据、单件模型、订单口径分析、费用科目汇总、结算月度汇总
 */
const path = require('path');
const { loadConfig, r2 } = require('./lib');
const calc = require('./engine/calc');
const build = require('./engine/build');
const statement = require('./engine/statement');

(async () => {
  const cfg = loadConfig();
  const R = calc.compute(cfg);

  if (R.warnings.length) {
    console.log('\n[数据完整性告警]');
    for (const w of R.warnings) console.log('  ⚠ ' + w);
  }

  const out = await build.render(R);

  console.log('\n[主文件]', out.mainPath);
  console.log('         sheets:', out.mainSheets.join(' | '));
  console.log('[备查文件]', out.backupPath);
  console.log('           sheets:', out.backupSheets.join(' | '));

  // 供应商结算单（对外可分发，每家一份独立文件）
  const noStmt = process.argv.includes('--no-statement');
  const stmt = await statement.renderSupplierStatements(R, noStmt ? { enabled: false } : {});
  if (stmt.enabled) {
    if (stmt.files.length) {
      console.log(`\n[供应商结算单] ${stmt.dir}  （共 ${stmt.files.length} 份，可直接发给供应商）`);
      for (const f of stmt.files) console.log('   · ' + path.basename(f));
    } else {
      console.log('\n[供应商结算单] 未生成：没有供应商有本期结算（检查 cfg.suppliers 与 productMap 是否配好）');
    }
    if (stmt.skipped.length) console.log(`   （本期无结算、已跳过：${stmt.skipped.join('、')}）`);
    if (stmt.unmapped) console.log(`   ⚠ ${stmt.unmapped} 个商品未映射供应商/结算价，未进入任何结算单（成本被低估）`);
  }

  const s = R.settle, o = R.orderCaliber, sup = R.supplier;
  console.log('\n================ 本期利润表（结算口径） ================');
  console.log(`适配器 / 平台   ${R.adapter.name} / ${cfg.platformLabel || R.adapter.label}`);
  console.log(`结算笔数        ${s.cnt}`);
  console.log(`结算收入        ${r2(s.income).toFixed(2)}  (实付 ${s.pay.toFixed(2)} + 补贴 ${s.subsidy.toFixed(2)}${s.refund > 0 ? ` - 退款 ${s.refund.toFixed(2)}` : ''})`);
  console.log(`平台服务费      ${s.fee.toFixed(2)}   (${s.feeRatePct}%${s.feeRateVals.length === 1 ? '，全单统一' : ''})`);
  console.log(`达人/渠道佣金   ${s.commission.toFixed(2)}`);
  console.log(`货款净收益      ${r2(s.net).toFixed(2)}`);
  for (const f of R.otherFees) console.log(`${f.label.padEnd(14)}  ${f.amount.toFixed(2)}   (${f.count}笔)`);
  console.log(`${(R.adLabelFinal || '推广费').padEnd(14)}  ${R.adv.amount.toFixed(2)}   ${R.adv.note}`);
  console.log(`平台侧净流入    ${R.platNet.toFixed(2)}`);
  console.log(`应付供应商货款  ${(-sup.totalPayable).toFixed(2)}  (${sup.totalBaseQty} 件 / ${sup.supAgg.length} 家供应商)`);
  console.log(`经营净利润      ${R.np.toFixed(2)}   净利率 ${(R.npm * 100).toFixed(2)}%`);
  console.log('\n---------------- 对照：订单口径 ----------------');
  console.log(`支付 ${o.paidAmt.toFixed(2)}（${o.paidCnt}单） / 退款 ${o.refundAmt.toFixed(2)}（${o.refundCnt}单，${(o.refRate * 100).toFixed(1)}%） / 净成交 ${o.doneAmt.toFixed(2)}（${o.doneCnt}单）`);
  if (sup.unmapped.length) console.log(`\n[注意] ${sup.unmapped.length} 个商品未映射结算价：${sup.unmapped.map((u) => u.name).join('、')}`);
  console.log('\n[done] 10_build_pnl');
})().catch((e) => { console.error('[fatal]', e.message, e.stack); process.exit(1); });
