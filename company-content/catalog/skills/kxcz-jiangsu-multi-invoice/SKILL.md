---
name: kxcz-jiangsu-multi-invoice
display_name: 江苏多单位开票核对
description: 为江苏有权限的企业管理开票主体档案，检查单张或批量蓝字发票资料、识别重复并逐张核对填开。
---

# 江苏多单位开票核对

执行副本 `tools/etax/kxcz-jiangsu-multi-invoice/scripts/duokaipiao.mjs`。依赖同级三个技能：登录、身份切换、蓝字发票填开。默认数据目录 `.kxcz/etax/`，新安装的单位档案为空；只导入用户授权管理的企业。

1. `units` 查看档案；`units import <单位.json>` 导入 `{"units":[{"alias":"简称","name":"全称","uscc":"实际18位税号","keyword":"切换关键词"}]}`。不填作者样例公司。确认用户实际有办税权限。
2. 用 `check <开票.json>` 做本地检查，`batch <批次.json>` 只生成分组计划。开票 JSON 字段及可用命令以脚本帮助和 `references/invoice-schema.md` 为准。先核对本地预览，不连接税局试开真实票据。
3. 在线时先 `prepare --unit <目标简称>` 并核对税号。`bill <开票.json> --dry-run` 仅填表预览；不要把它说成完全只读。
4. 当前公司版关闭自动开具：原包未完整核对网页中的税收分类和税率。本人须在填表预览后核对销售方、购买方、票种、明细、税率与金额，手动点击开具；同批也逐张核对。扫码和人脸识别由本人完成。
5. 重复记录先核对税局发票记录和本地账本。`--allow-dup` 只在用户明确确认确实要再开一张时使用。未知结果不得以重试代替核对。

实际发票号码缺失时结果为 `awaiting_verification`，并不代表成功；交付当次状态、企业、金额和待核对事项。本地账本不是税务局正式开票记录的替代。
