import { readFile, mkdir } from 'node:fs/promises';
import { dirname } from 'node:path';
import { ExcelJS } from './lib/runtime-deps.js';

const [input, output] = process.argv.slice(2);
if (!input || !output) throw new Error('Usage: node offline_reconciliation.mjs input.json output.xlsx');
const data = JSON.parse(await readFile(input, 'utf8'));
if (!data.currency || !Number.isFinite(data.opening) || !Array.isArray(data.transactions)) throw new Error('Supply currency, opening, transactions');
const workbook = new ExcelJS.Workbook();
const sheet = workbook.addWorksheet('离线对账');
sheet.addRow(['离线输入演示；未连接Mercury/Stripe', data.currency]);
sheet.addRow(['事项', '变动', '余额']);
sheet.addRow(['期初', null, data.opening]);
let balance = data.opening;
for (const item of data.transactions) {
  if (!Number.isFinite(item.amount)) throw new Error('Each transaction amount must be finite');
  balance += item.amount;
  const number = sheet.rowCount + 1;
  sheet.addRow([String(item.label), item.amount, { formula: `C${number - 1}+B${number}`, result: balance }]);
}
sheet.addRow(['计算期末', null, balance]);
sheet.columns.forEach(column => { column.width = 35; });
await mkdir(dirname(output), { recursive: true });
await workbook.xlsx.writeFile(output);
console.log(JSON.stringify({ file: output, currency: data.currency, ending: balance, connected: false }));
