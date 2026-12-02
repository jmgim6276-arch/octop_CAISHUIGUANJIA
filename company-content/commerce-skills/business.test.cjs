const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const root = path.join(__dirname,'skills/kxcz-doudian-accounting/scripts');
const model = require(path.join(root,'engine/model'));
const calc = require(path.join(root,'engine/calc'));

function fixture(t, changes={}) {
  const workDir=fs.mkdtempSync(path.join(os.tmpdir(),'kxcz-commerce-test-'));
  t.after(()=>fs.rmSync(workDir,{recursive:true,force:true}));
  const data={
    orders:[{orderId:'TEST-1',createTime:'2026-10-01',payTime:'2026-10-01',status:'已完成',payAmount:100,refundAmount:0,productId:'P1',productName:'虚构商品',qty:2}],
    settlements:[{orderId:'TEST-1',settleTime:'2026-10-05',payAmount:100,platformFee:1,commission:4,refundAmount:0}],
    fees:[], ads:{totalSpend:0}, ...changes,
  };
  for(const [name,value] of Object.entries(data))fs.writeFileSync(path.join(workDir,`std_${name}.json`),JSON.stringify(value));
  return {adapter:'doudian',workDir,reportMonth:'2026-10',suppliers:[{code:'S1',name:'虚构供应商'}],productMap:[{pid:'P1',supCode:'S1',price:25,share:1,caliber:'净完成件数'}]};
}
test('paid but unfulfilled orders are not refunds',()=>{
 const orders=[model.normalizeOrder({orderId:'P',createTime:'2026-10-01',payTime:'2026-10-01',status:'待发货',payAmount:100,refundAmount:0,qty:1})];
 const result=model.rollupOrdersByMonth(orders)['2026-10'];
 assert.equal(result.refundAmt,0); assert.equal(result.refundCnt,0);
});
test('actual refund amount is independent of completed status',()=>{
 const result=model.rollupOrdersByMonth([model.normalizeOrder({orderId:'P',createTime:'2026-10-01',payTime:'2026-10-01',status:'已完成',payAmount:100,refundAmount:20,qty:1})])['2026-10'];
 assert.equal(result.refundAmt,20);
});
test('refund on a later line of one order is counted once',()=>{
 const rows=[0,20,10].map(refundAmount=>model.normalizeOrder({orderId:'ONE',createTime:'2026-10-01',payTime:'2026-10-01',status:'已完成',payAmount:100,refundAmount,qty:1}));
 const result=model.rollupOrdersByMonth(rows)['2026-10'];assert.equal(result.refundCnt,1);assert.equal(result.refundAmt,30);
});
test('ambiguous product costs are rejected',t=>{const cfg=fixture(t);cfg.productMap.push({...cfg.productMap[0],price:30});assert.throws(()=>calc.compute(cfg),/多份成本映射/);});
test('net settlement fallback subtracts refunds',()=>{
 assert.equal(model.normalizeSettlement({payAmount:100,refundAmount:20,platformFee:1,commission:4}).netEarning,75);
});
test('cross-month settlement matches corresponding order cost',t=>{
 const cfg=fixture(t,{orders:[{orderId:'TEST-1',createTime:'2026-09-29',payTime:'2026-09-29',status:'已完成',payAmount:100,productId:'P1',productName:'虚构商品',qty:2}]});
 const r=calc.compute(cfg); assert.equal(r.supplier.totalPayable,50); assert.equal(r.np,45);
});
test('missing price cannot become zero-cost profit',t=>{const cfg=fixture(t);cfg.productMap=[];assert.throws(()=>calc.compute(cfg),/成本|映射/);});
test('unknown supplier cannot disappear from costs',t=>{const cfg=fixture(t);cfg.suppliers=[];assert.throws(()=>calc.compute(cfg),/供应商/);});
test('missing advertising data is not zero spending',t=>{const cfg=fixture(t,{ads:{totalSpend:null}});assert.throws(()=>calc.compute(cfg),/广告/);});
test('partial refund without quantity evidence blocks final settlement',t=>{
 const cfg=fixture(t,{orders:[{orderId:'TEST-1',createTime:'2026-10-01',payTime:'2026-10-01',status:'已完成',payAmount:100,refundAmount:20,productId:'P1',productName:'虚构商品',qty:2}]});
 assert.throws(()=>calc.compute(cfg),/退款.*件数|件数.*退款/);
});
test('expense reversal reduces expenses',()=>{
 const groups=calc.classifyFees([{category:'配送费',remark:'',direction:'出账',amount:10},{category:'配送费',remark:'',direction:'入账',amount:2}],[{match:'配送费',label:'运费',include:true}]);
 assert.equal(groups[0].amount,8);
});
test('settled orders missing from order export block final report',t=>{const cfg=fixture(t,{orders:[]});assert.throws(()=>calc.compute(cfg),/订单/);});
test('undefined reporting month is rejected',t=>{const cfg=fixture(t);cfg.reportMonth='';assert.throws(()=>calc.compute(cfg),/月份|reportMonth/);});
test('exported currency and percentage cells retain number formats',async t=>{
 if (!process.env.KXCZ_NODE_RUNTIME) {t.skip('Set KXCZ_NODE_RUNTIME to the installed company runtime');return;}
 const cfg=fixture(t);cfg.outDir=cfg.workDir;
 const result=await require(path.join(root,'engine/build')).render(calc.compute(cfg));
 const EJS=require(path.join(root,'lib')).resolveModule('exceljs');const wb=new EJS.Workbook();await wb.xlsx.readFile(result.mainPath);
 const sheet=wb.worksheets[0];assert.match(sheet.getCell('C7').numFmt,/0\.00/);assert.equal(sheet.getCell('C14').numFmt,'0.00%');
});
