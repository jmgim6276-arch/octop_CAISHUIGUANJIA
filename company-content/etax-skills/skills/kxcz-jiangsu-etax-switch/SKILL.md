---
name: kxcz-jiangsu-etax-switch
display_name: 江苏办税身份切换
description: 在已登录的江苏电子税务局中查询和切换用户有权限的企业身份，切换后核对企业名称与税号。
---

# 江苏办税身份切换

先读取同包 `kxcz-jiangsu-etax-login/SKILL.md` 并确认已由本人登录。执行副本 `tools/etax/kxcz-jiangsu-etax-switch/scripts/etax-switch.mjs`；先不带参数查看实际命令帮助，使用 `status` 查看当前企业，再按帮助查询或切换。

须有用户指定的目标企业全称和税号；多条候选时交付候选让用户辨认，不能只按简称猜测。切换后重新用登录技能的 `status` 比对完整税号。身份认证由本人完成，不能把点击成功当作切换成功。切换不代表用户授权开票、申报或缴款。

所有数据保存在当前工作区 `.kxcz/etax/`，默认端口 9333。省份、登录环境和页面结构改变时停止自动切换并说明当前状态。
