import {test} from 'node:test';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const root=path.join(path.dirname(fileURLToPath(import.meta.url)),'skills');
const vat=path.join(root,'kxcz-jiangsu-vat/scripts/vat-declare.mjs');
const invoice=path.join(root,'kxcz-jiangsu-invoice/scripts/complete_invoice_face_auth.js');
function run(script,args=[],env={}) {return spawnSync(process.execPath,[script,...args],{encoding:'utf8',timeout:10000,env:{...process.env,ETAX_CDP_PORT:'19998',...env}});}
test('VAT requires period and all comparison amounts before connecting',()=>{
 const r=run(vat,['submit','--confirm','913200000000000000']);assert.equal(r.status,5);assert.match(r.stdout,/所属期|period/);
});
test('VAT disallows force bypass',()=>{
 const r=run(vat,['submit','--confirm','913200000000000000','--period','2026-10','--sales','0','--output-tax','0','--input-tax','0','--payable','0','--force']);assert.equal(r.status,5);assert.match(r.stdout,/force|跳过/);
});
test('VAT rejects nonfinite values',()=>{
 const r=run(vat,['submit','--confirm','913200000000000000','--period','2026-10','--sales','NaN','--output-tax','0','--input-tax','0','--payable','0']);assert.equal(r.status,5);assert.match(r.stdout,/数值|金额/);
});
test('CAPTCHA is left to the human',()=>{
 const r=run(vat,['captcha','--go']);assert.equal(r.status,5);assert.match(r.stdout,/本人|手动/);
});
test('direct invoice invocation cannot bypass subject validation',()=>{
 const r=run(invoice,[],{KXCZ_EXPECT_SELLER:'',KXCZ_EXPECT_BUYER:''});assert.equal(r.status,5);assert.match(r.stdout+r.stderr,/主体|多单位/);
});
test('new installation contains no preloaded taxpayer companies',t=>{
 const folder=fs.mkdtempSync(path.join(os.tmpdir(),'kxcz-etax-test-'));t.after(()=>fs.rmSync(folder,{recursive:true,force:true}));
 const r=run(path.join(root,'kxcz-jiangsu-multi-invoice/scripts/duokaipiao.mjs'),['units'],{KXCZ_ETAX_DATA:folder});
 assert.equal(r.status,0,r.stdout+r.stderr);assert.deepEqual(JSON.parse(fs.readFileSync(path.join(folder,'etax-units.json'),'utf8')).units,[]);
});
test('VAT parser upstream selftest stays green',()=>{const r=run(vat,['selftest']);assert.equal(r.status,0,r.stdout+r.stderr);});
test('automatic invoicing stays disabled until tax classification is verified',t=>{
 const folder=fs.mkdtempSync(path.join(os.tmpdir(),'kxcz-invoice-test-'));t.after(()=>fs.rmSync(folder,{recursive:true,force:true}));
 const input=path.join(folder,'invoice.json');
 fs.writeFileSync(input,JSON.stringify({sellerName:'虚构销售方',sellerUscc:'913200000000000000',buyerName:'虚构购买方',buyerUscc:'913200000000000001',ticketType:'普通发票',items:[{name:'虚构商品',amount:100}]}));
 const r=run(path.join(root,'kxcz-jiangsu-multi-invoice/scripts/duokaipiao.mjs'),['bill',input,'--confirm','913200000000000001'],{KXCZ_ETAX_DATA:folder});
 assert.equal(r.status,5,r.stdout+r.stderr);assert.match(r.stdout,/税收分类|税率/);
});
