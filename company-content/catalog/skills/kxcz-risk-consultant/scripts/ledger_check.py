#!/usr/bin/env python3
"""科目辅助余额表勾稽检查器（数据分析模式第 1-2 步的固定检查项落成脚本）。

读财务软件导出的"科目辅助余额表"xlsx（列结构：核算账簿/科目编码/科目名称/
辅助项/期初方向/期初金额/本期借/本期贷/本年借/本年贷/期末方向/期末金额），
跑标准勾稽检查项，输出本库**风险触发信号语言**的异常清单（每条含科目锚定数字），
供 AI 层直接喂给 execute(信号) 走双路回查（SKILL.md 第五步第 3 步）。

用法:
  python scripts/ledger_check.py <科目余额表.xlsx> [--sheet 科目辅助余额表] [--json]

设计边界：只做"数据→信号"翻译，不做税款精算（补缴测算按卡片规则由 AI/专业申报给）；
          每条检查项注明触发阈值，阈值是"值得人工复核"的入选线不是定性线。
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

import openpyxl

# 检查项用的科目关键词（匹配科目名称包含即命中；财务软件科目命名差异大，宁可多报）
SUBJ = {
    "预收/合同负债": ["预收账款", "合同负债"],
    "应付职工薪酬": ["应付职工薪酬", "应付工资"],
    "其他应收款": ["其他应收款"],
    "其他应付款": ["其他应付款"],
    "房产原值": ["固定资产_房屋", "房屋"],
    "无形资产土地": ["土地使用权"],
    "税金及附加": ["税金及附加"],
    "应交税费其他": ["应交其他税金", "应交税费_其他"],
    "实收资本": ["实收资本", "资本公积"],
    "财务费用利息": ["利息支出"],
    "出租收入": ["出租"],
    "坏账准备": ["坏账准备"],
}


def _normalize_code(raw: str) -> str:
    """科目编码归一：去点位分隔符（'1002.01.02'→'10020102'）、去非数字。"""
    digits = "".join(ch for ch in raw if ch.isdigit())
    return digits


def _detect_format(header_rows: List[tuple]) -> Optional[str]:
    """识别表头结构：A=12列辅助余额表（方向+金额合并），B=8列余额表（借贷分列）。

    A 表头3行（科目编码/科目名称/辅助项/期初方向/期初金额/.../期末方向/期末金额），
    数据从第4行；B 表头1行（科目代码/名称/期初借/期初贷/本年借/本年贷/期末借/期末贷），
    数据从第2行。"""
    for hr in header_rows:
        cells = [str(c or "") for c in hr]
        joined = "".join(cells)
        if "期初借" in joined or ("期末借" in joined and "期末贷" in joined):
            return "B"
        if "辅助项" in joined or "方向" in joined:
            return "A"
    return None


def load_rows(path: Path, sheet: Optional[str]) -> List[dict]:
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb[sheet] if sheet else wb[wb.sheetnames[0]]
    raw = list(ws.iter_rows(values_only=True))
    if not raw:
        return []

    fmt = _detect_format(raw[:4])
    if fmt == "A":
        data_start = 4
        rows = []
        for r in raw[data_start:]:
            code = _normalize_code(str(r[1] or ""))
            if not code:
                continue
            rows.append({
                "code": code, "name": str(r[2] or ""), "aux": str(r[3] or ""),
                "begin_d": r[4], "begin": _f(r[5]),
                "yb_debit": _f(r[8]), "yb_credit": _f(r[9]),
                "end_d": r[10], "end": _f(r[11]),
            })
        return rows
    elif fmt == "B":
        data_start = 2
        rows = []
        for r in raw[data_start:]:
            code = _normalize_code(str(r[0] or ""))
            name = str(r[1] or "").strip()
            if not code or not name or name in ("合计", "总计", "小计"):
                continue
            end = (_f(r[6]) or 0) - (_f(r[7]) or 0)  # 借-贷 合成带符号余额
            begin = (_f(r[2]) or 0) - (_f(r[3]) or 0)
            rows.append({
                "code": code, "name": name, "aux": "",  # B表辅助行名称以[..]开头
                "begin_d": None, "begin": begin,
                "yb_debit": _f(r[4]), "yb_credit": _f(r[5]),
                "end_d": None, "end": end,
            })
        return rows
    return []


def _f(v) -> Optional[float]:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _topmost_matched(rows: List[dict], keys: List[str], prefix: str = "",
                     exclude: tuple = ()) -> List[dict]:
    """名称含关键词的**最上层**科目汇总行（层级无关）。

    不同财务软件科目位数不一（本表合同负债=2204 四位、房屋建筑物=160101 六位），
    固定层级假设会漏检。改为：命中的行里，若另一命中行的编码是它的前缀
    （更上层汇总），则只留最上层；**同码多行**（科目汇总行 + N 条辅助明细行）
    只留辅助项为空的汇总行，避免辅助明细重复加总（实测出租收入被算成 2 倍）。
    prefix：可选的编码前缀过滤（如 "22" 只看负债类）。
    exclude：名称含这些词的行剔除（如 "累计"——房屋原值统计须排除累计折旧）。"""
    matched = [r for r in rows if any(k in r["name"] for k in keys)
               and not any(x in r["name"] for x in exclude)
               and r["code"].startswith(prefix)]
    # 第一步：同码去重——A表汇总行 aux 为空；B表辅助行名称以"["开头。
    # 汇总行存在留汇总行，否则留同码首行。
    def _is_summary(r: dict) -> bool:
        return not r["aux"] and not r["name"].lstrip().startswith("[")

    by_code: Dict[str, List[dict]] = {}
    for r in matched:
        by_code.setdefault(r["code"], []).append(r)
    deduped = []
    for code, group in by_code.items():
        summary = next((r for r in group if _is_summary(r)), group[0])
        deduped.append(summary)
    # 第二步：跨码去重——编码是其他命中码前缀的只留最上层
    return [r for r in deduped
            if not any(o is not r and r["code"].startswith(o["code"])
                       and o["code"] != r["code"] for o in deduped)]


def _subject_total(rows: List[dict], keys: List[str], prefix: str = "",
                   exclude: tuple = ()) -> Optional[float]:
    total = None
    for row in _topmost_matched(rows, keys, prefix, exclude):
        total = (total or 0) + (row["end"] or 0)
    return total


def _flow(rows: List[dict], keys: List[str], prefix: str = "",
          exclude: tuple = ()) -> Dict[str, float]:
    out = {"debit": 0.0, "credit": 0.0}
    for row in _topmost_matched(rows, keys, prefix, exclude):
        out["debit"] += row["yb_debit"] or 0
        out["credit"] += row["yb_credit"] or 0
    return out


def check_all(rows: List[dict]) -> List[dict]:
    findings: List[dict] = []

    def add(signal: str, subject: str, evidence: str, note: str = ""):
        findings.append({"signal": signal, "subject": subject,
                         "evidence": evidence, "note": note})

    # ── 1. 预收/合同负债冻结挂账 ──────────────────────────────
    # 余额方向归一：A表带方向列已归一；B表借贷合成为负（贷方余额），比较前取 abs
    adv_end = _subject_total(rows, SUBJ["预收/合同负债"])
    adv_flow = _flow(rows, SUBJ["预收/合同负债"])
    if adv_end and abs(adv_end) > 10000:
        adv_mag = abs(adv_end)
        if adv_flow["debit"] < adv_mag * 0.05:  # 全年借方结转<期末5% ≈ 冻结
            add("预收账款长期挂账", "预收账款/合同负债",
                f"期末余额 {adv_mag:,.2f}，本年借方结转仅 {adv_flow['debit']:,.2f}"
                f"（<5%），全年基本未确认收入")
        # 收入规模对比（其他业务收入+主营业务收入科目粗取）
        rev = _flow(rows, ["收入"])["credit"]
        if rev and rev > 0 and adv_mag > rev * 10:
            add("预收账款长期挂账", "预收账款/合同负债",
                f"期末 {adv_mag:,.2f} 是全年收入贷方 {rev:,.2f} 的 "
                f"{adv_mag / max(rev, 1):.0f} 倍——与经营规模严重不匹配（加重因素）")

    # ── 2. 应付职工薪酬跨年冻结 ────────────────────────────────
    pay_rows = _topmost_matched(rows, SUBJ["应付职工薪酬"], prefix="22")
    pay = sum(r["end"] or 0 for r in pay_rows) or None
    pay_begin = sum(r["begin"] or 0 for r in pay_rows) or None
    if pay and pay_begin and abs(pay - pay_begin) < abs(pay) * 0.02 and abs(pay) > 10000:
        add("应付职工薪酬跨年挂账未发放", "应付职工薪酬_工资及奖金",
            f"期初 {abs(pay_begin):,.2f} ≈ 期末 {abs(pay):,.2f}（差异<2%），存量工资多年未发放未冲销")

    # ── 3. 持有房产但税金及附加近零（房产税/土地使用税痕迹） ──
    bldg = _subject_total(rows, SUBJ["房产原值"], prefix="1601", exclude=("累计",))
    land = _subject_total(rows, SUBJ["无形资产土地"], prefix="1701", exclude=("累计",))
    surtax = _flow(rows, SUBJ["税金及附加"])["debit"]
    if (bldg or 0) > 1000000 and surtax < 10000:
        add("房产税城镇土地使用税未申报", "固定资产_房屋建筑物/税金及附加",
            f"房屋原值 {bldg:,.2f}" + (f"、土地使用权 {land:,.2f}" if land else "") +
            f"，全年税金及附加借方仅 {surtax:,.2f}——两税无计提缴纳痕迹，需核验税源登记")

    # ── 4. 城建税与流转税勾稽 ────────────────────────────────
    # 应交增值税(销项+简易+未交)本年贷方 vs 城建税本年借方×0.07(市区)
    vat_credit = 0.0
    for row in _topmost_matched(rows, ["销项税额", "简易计税", "转出未交增值税"],
                                prefix="2221"):
        vat_credit += row["yb_credit"] or 0
    # 只看 2221 负债户借方（实际缴纳），避免 6403 费用户同额双重计数
    urban = _flow(rows, ["城市维护建设税"], prefix="2221")["debit"]
    if vat_credit > 1000 and urban > 0:
        implied = vat_credit * 0.07  # 市区7%口径，县城5%需换算
        if urban < implied * 0.8:
            add("补缴流转税未同步附加", "应交税费_城建税",
                f"流转税计提约 {vat_credit:,.2f} 隐含城建税 {implied:,.2f}"
                f"（7%市区口径），实际缴纳 {urban:,.2f}")

    # ── 5. 关联资金占用粗筛（内部往来规模 vs 权益） ───────────
    # 量级比较前归一符号（B表负债权益为负值），无关联往来科目则跳过
    receiv_in = _subject_total(rows, ["其他应收款_内部"], prefix="122")
    pay_in = _subject_total(rows, ["其他应付款_内部"], prefix="224")
    equity = _subject_total(rows, SUBJ["实收资本"], prefix="4")
    debt = abs(receiv_in or 0) + abs(pay_in or 0)
    eq_mag = abs(equity or 0)
    if eq_mag > 0 and debt > eq_mag * 2 and debt > 1000000:
        add("关联方债资比例超标", "其他应收/应付款_内部",
            f"关联往来合计约 {debt:,.2f} vs 权益 {eq_mag:,.2f}，粗算债资比 "
            f"{debt / eq_mag:.1f}:1（超非金融企业 2:1 标准，需按月度加权精算）")
    # 利息计提未付：内部借款利息科目余额（科目汇总行，非辅助明细）
    for row in rows:
        if "利息" in row["name"] and "借款" in row["name"] \
                and row["name"].endswith("利息") and abs(row["end"] or 0) > 100000 \
                and row["aux"] == "" and not row["name"].lstrip().startswith("["):
            add("关联方利息计提未实际支付", row["name"],
                f"应付关联方利息期末挂账 {abs(row['end']):,.2f}——税前扣除以实际支付为前提")
            break

    # ── 6. 个人大额往来挂账 ──────────────────────────────────
    # 机构关键词排除法：辅助项名称不含机构特征词的即个人（编码前缀不影响判断）
    # A表看 aux 列；B表辅助行名称以 [..] 开头且并科目的 aux 为空——双形态都覆盖
    ORG_MARKS = ("公司", "院", "中心", "事务所", "局", "银行", "政府", "协会", "医院", "学校")
    person_max = []
    for row in rows:
        aux = row["aux"] or (row["name"] if row["name"].lstrip().startswith("[") else "")
        if "其他应收款" not in row["name"] and not row["code"].startswith("1221"):
            continue
        if aux and row["end"] and abs(row["end"]) > 300000:
            if not any(m in aux for m in ORG_MARKS):
                person_max.append((aux.split("/")[0][:40], abs(row["end"])))
    if person_max:
        detail = "；".join(f"{n} {v:,.0f}" for n, v in sorted(person_max,
                      key=lambda x: -x[1])[:3])
        add("个人借款跨年未收回", "其他应收款（个人辅助明细）",
            f"个人名义大额挂账 {len(person_max)} 笔，前三大：{detail}"
            f"——需甄别是否股东/员工（视同分红/扣缴风险）")

    # ── 7. 出租收入与从租房产税勾稽 ──────────────────────────
    rent = _flow(rows, SUBJ["出租收入"])["credit"]
    if rent > 100000:
        add("出租房产从租计征房产税", "其他业务收入_出租固定资产",
            f"本年出租收入 {rent:,.2f} → 从租房产税应约 {rent * 0.12:,.0f}"
            f"（12%，若含税先换算）——核对是否已申报，含免租期从价切换")

    # ── 8. 暂估应付长期挂账（跨年未取得发票） ──────────────────
    # 暂估成本已入账但供应商发票未到：汇算清缴前(次年5.31)未取得不得税前扣除（28号公告）
    accrual = _topmost_matched(rows, ["暂估"], prefix="2202")
    acc_end = sum(abs(r["end"] or 0) for r in accrual)
    if acc_end > 100000:
        add("暂估应付跨年未取得发票", "应付账款_暂估",
            f"暂估应付期末挂账 {acc_end:,.2f}——跨年暂估成本汇算清缴结束前"
            f"未取得发票的部分不得税前扣除，需核验补票情况")

    # ── 9. 待认证/待抵扣进项税额年末留滞 ──────────────────────
    # 大额留滞或因迟延认证丢失抵扣权（认证期限已取消，但迟延抵扣占用资金+异常画像）
    for label, keys in (("待认证进项税额", ["待认证"]), ("待抵扣进项税额", ["待抵扣"])):
        bal = _subject_total(rows, keys, prefix="2221")
        if bal and abs(bal) > 100000:
            add("进项税额长期未认证抵扣", label,
                f"{label}期末余额 {abs(bal):,.2f}——长期未勾选认证，"
                f"需核验是否存在逾期未抵扣/异常凭证")

    return findings


def main() -> int:
    ap = argparse.ArgumentParser(description="科目余额表勾稽检查→风险信号清单")
    ap.add_argument("xlsx", help="科目辅助余额表 xlsx 路径")
    ap.add_argument("--sheet", default=None, help="工作表名（默认第一个）")
    ap.add_argument("--json", action="store_true", help="JSON 输出（供程序消费）")
    args = ap.parse_args()

    path = Path(args.xlsx)
    if not path.exists():
        print(f"❌ 文件不存在: {path}", file=sys.stderr)
        return 1
    rows = load_rows(path, args.sheet)
    if not rows:
        print("❌ 未解析到数据行（确认表结构：第4行起为数据）", file=sys.stderr)
        return 1

    findings = check_all(rows)
    if args.json:
        print(json.dumps({"rows": len(rows), "findings": findings},
                         ensure_ascii=False, indent=2))
        return 0

    print(f"📊 科目余额表勾稽检查：{len(rows)} 行数据，命中 {len(findings)} 项异常信号\n")
    for i, f in enumerate(findings, 1):
        print(f"{i}. 【{f['signal']}】 {f['subject']}")
        print(f"   证据: {f['evidence']}")
        if f["note"]:
            print(f"   备注: {f['note']}")
        print()
    if not findings:
        print("⚪ 标准检查项未命中——仅覆盖固定检查项，AI 层仍需按第五步做业务语境分析")
    print("下一步: 将上述信号逐条走 execute(信号) 双路回查（SKILL.md 第五步第 3 步）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
