/** Evidence required before producing a complete profit/settlement report. */
const fs = require('fs');
const path = require('path');
const {ymOf} = require('../lib');

function validateReport(model, cfg) {
  const errors=[];
  if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(cfg.reportMonth || '')) errors.push('请指定有效出表月份 reportMonth');
  for (const name of ['orders','settlements','fees','ads']) {
    if (!fs.existsSync(path.join(cfg.workDir,`std_${name}.json`))) errors.push(`缺少 ${name} 原始导入数据；无发生额也须明确提供空表或零值`);
  }
  if (model.ads.totalSpend == null || !Number.isFinite(Number(model.ads.totalSpend)) || Number(model.ads.totalSpend)<0) errors.push('广告消耗待核对；确认本期无消耗时填写 0');
  for (const row of model.settlements) if (!row.settleTime) errors.push(`结算 ${row.orderId} 缺结算时间`);
  for (const row of model.fees) {
    if (!row.time || !/入账|收入|贷入|credit|出账|支出|debit/i.test(row.direction)) errors.push('费用流水缺期间或收付方向');
  }
  const settlements=model.settlements.filter(row=>ymOf(row.settleTime)===cfg.reportMonth);
  for (const settled of settlements) {
    const orders=model.orders.filter(row=>row.orderId===settled.orderId);
    if (!orders.length) errors.push(`结算订单 ${settled.orderId} 缺对应订单明细（含跨月订单）`);
    for (const row of orders) {
      const mapping=(cfg.productMap||[]).find(m=>m.pid && String(m.pid)===row.productId)
        ||(cfg.productMap||[]).find(m=>m.pname===row.productName||m.srcName===row.productName);
      if (!mapping || mapping.price==null || mapping.price==='' || !Number.isFinite(Number(mapping.price)) || Number(mapping.price)<0) {
        errors.push(`商品 ${row.productName||row.productId} 的成本映射或结算价格缺失`); continue;
      }
      const suppliers=(cfg.suppliers||[]).filter(s=>mapping.supCode ? s.code===mapping.supCode : s.name===mapping.supName);
      const sameProduct=(cfg.productMap||[]).filter(m=>row.productId ? String(m.pid)===row.productId : m.pname===row.productName);
      if (sameProduct.length>1) errors.push(`商品 ${row.productName} 存在多份成本映射，请核对有效价格`);
      const skus=new Set(model.orders.filter(o=>o.productId===row.productId && o.productName===row.productName).map(o=>o.skuName).filter(Boolean));
      if (skus.size>1 && mapping.uniformSkuPrice!==true) errors.push(`商品 ${row.productName} 含多个规格，请确认统一结算价 uniformSkuPrice，或按独立标识拆分不同价格的规格`);
      if (suppliers.length!==1) errors.push(`商品 ${row.productName} 须唯一对应供应商`);
      if (mapping.share!=null && (!Number.isFinite(Number(mapping.share)) || Number(mapping.share)<0 || Number(mapping.share)>1)) errors.push('供应商分成比例须在 0 到 1 之间');
      if (!row.payTime || row.qty<=0) errors.push(`订单 ${row.orderId} 缺支付时间或有效件数`);
      if (row.refundAmount>0 && row.refundAmount<row.payAmount && row.refundQty==null) errors.push(`订单 ${row.orderId} 部分退款缺退款件数，不能用退款金额推断退货量`);
      if (row.refundQty!=null && (row.refundQty<0 || row.refundQty>row.qty)) errors.push(`订单 ${row.orderId} 退款件数超出购买量`);
      if (!row.statusDone && row.refundAmount<row.payAmount) errors.push(`结算订单 ${row.orderId} 尚未完成或状态待核对`);
    }
  }
  if (errors.length) throw new Error('核算资料待补齐：\n'+[...new Set(errors)].join('\n'));
}
module.exports={validateReport};
