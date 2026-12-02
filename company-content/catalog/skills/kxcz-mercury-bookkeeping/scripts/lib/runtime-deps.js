import { createRequire } from 'node:module';
import { join } from 'node:path';

// An isolated, application-owned dependency runtime; no global npm installation.
const requireDependency = process.env.KXCZ_NODE_RUNTIME
  ? createRequire(join(process.env.KXCZ_NODE_RUNTIME, 'package.json'))
  : createRequire(import.meta.url);

export const Database = requireDependency('better-sqlite3');
export const ExcelJS = requireDependency('exceljs');
