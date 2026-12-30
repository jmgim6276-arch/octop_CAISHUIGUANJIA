"""Portable opportunity workbook. Run only in the owner's private workspace."""

import argparse
import json
import os
import re
from datetime import date, datetime
from hashlib import sha256
from math import isfinite
from pathlib import Path
from time import sleep
from urllib.request import HTTPRedirectHandler, Request, build_opener

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

FIELDS = {
    "客户": "客户编号 企业全称 行业 地区 资料来源 资料日期 经营变化 资质名称 证照到期 关联动态 出海动态 已购服务 决策角色 下次跟进",
    "授权账表": "客户编号 期间 授权依据 授权到期 收入 上期收入 经营现金流 上期经营现金流 应收 一年以上应收 研发投入 辅助账 存货周转率 上期周转率 股东借款余额",
    "产品库": "类别 产品 报价 交付条件 负责人",
    "日历": "事项 地区 行业 截止日 官方依据 已核验",
    "跟进": "商机编号 状态 负责人 下次跟进 备注 记录日期",
    "专业预警": "客户编号 期间 授权依据 授权到期 指标编号 异常表现 依据 风险等级 复核人 复查日 复核结果 允许服务建议 建议类别",
}
CLOSED = {"成交", "失单", "排除", "已办理"}
CONFIRMED = {"已确认", "方案沟通", "报价"}
REVIEWS = {"待复核", "处理中", "已解除", "正常解释", "确认额外需求"}
PRODUCTS = dict(
    zip(
        ["经营", "资质", "关联", "跨境", "现金流", "应收", "研发", "库存", "往来", "政策", "工商"],
        [
            "财务外包",
            "证照续期",
            "关联交易梳理",
            "跨境财税咨询",
            "业财诊断",
            "回款管理",
            "研发辅助账",
            "库存清查",
            "往来清理",
            "合规托管",
            "工商变更复核",
        ],
        strict=True,
    )
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(url, token=None):
    req = Request(url, headers={"Authorization": token} if token else {})
    with build_opener(NoRedirect).open(req, timeout=12) as response:
        return response.read(2000000)


def changes(code, token):
    if not re.fullmatch("[0-9A-Z]{18}", code):
        raise ValueError("需统一社会信用代码")
    data = json.loads(
        fetch(
            "https://open.api.tianyancha.com/services/open/ic/changeinfo/2.0?keyword="
            + code
            + "&pageNum=1&pageSize=20",
            token,
        )
    )
    if str(data.get("error_code")) == "300000":
        return []
    if str(data.get("error_code")) != "0":
        raise RuntimeError(str(data.get("error_code")))
    return [
        (str(i["changeTime"])[:10], str(i["changeItem"])[:100]) for i in data["result"]["items"]
    ]


def day(value):
    return date.fromisoformat(str(value)[:10])


def number(value):
    result = float(value.replace(",", ""))
    if not isfinite(result):
        raise ValueError("非有限数字")
    return result


def normalize(value):
    if isinstance(value, datetime):
        return value.date().isoformat()
    return str(value).strip() if value is not None else ""


def permitted(row, today):
    try:
        return bool(
            row["授权依据"] and row["期间"] and date.fromisoformat(row["授权到期"]) >= today
        )
    except ValueError:
        return False


def read_tables(src, tables, authorized, issues):
    wb = load_workbook(src, read_only=True, keep_links=False)
    try:
        for name, header in FIELDS.items():
            if name == "专业预警" and name not in wb.sheetnames:
                continue  # Original ledger
            if name not in wb.sheetnames:
                raise ValueError("缺少台账工作表：" + name)
            rows = wb[name].iter_rows()
            if [c.value for c in next(rows, ())] != header.split():
                raise ValueError(name + "表头不匹配")
            for index, row in enumerate(rows, 2):
                if name in ("专业预警", "授权账表") and not authorized:
                    if any(c.value is not None for c in row):
                        issues.append([name, f"第{index}行跳过，未确认授权"])
                    continue
                if any(c.data_type in ("f", "e") for c in row):
                    raise ValueError(f"{name}第{index}行含公式或错误，请粘贴为值")
                values = [normalize(c.value) for c in row]
                if any(values):
                    tables[name].append(dict(zip(header.split(), values, strict=True)))
    finally:
        wb.close()


def sheet(book, name, headers, rows):
    ws = book.create_sheet(name)
    ws.append(headers.split())
    for idx, row in enumerate(rows, 2):
        ws.append(list(row))
        for col in range(1, len(row) + 1):
            cell = ws.cell(idx, col)
            if cell.data_type == "f":
                cell.data_type = "s"
            cell.alignment = Alignment(wrap_text=True, vertical="center")
        ws.row_dimensions[idx].height = 70
    for cell in ws[1]:
        cell.fill = PatternFill("solid", fgColor="13546B")
        cell.font = Font(color="FFFFFF", bold=True)
        ws.column_dimensions[cell.column_letter].width = (
            44
            if cell.value
            in [
                "商机编号",
                "事项编号",
                "下一步",
                "事项",
                "说明",
                "异常表现",
                "触发原因",
                "商机",
                "解决方案",
                "依据",
                "备注",
                "官方依据",
            ]
            else 23
        )
    ws.sheet_view.showGridLines = False
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.print_title_rows = "1:1"
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = ws.dimensions


def template_choices(book):
    from openpyxl.worksheet.datavalidation import DataValidation

    for name, column, options in (
        ("授权账表", "L", ["有", "无", "未知"]),
        ("日历", "F", ["是", "否"]),
        (
            "跟进",
            "B",
            ["待核实", "已确认", "方案沟通", "报价", "暂停", "成交", "失单", "排除", "已办理"],
        ),
        ("专业预警", "K", sorted(REVIEWS)),
        ("专业预警", "L", ["是", "否"]),
        ("专业预警", "M", list(PRODUCTS)),
    ):
        choice = DataValidation(
            type="list", formula1='"' + ",".join(options) + '"', allow_blank=True
        )
        choice.showErrorMessage = True
        choice.error = "请从列表选择。"
        book[name].add_data_validation(choice)
        choice.add(f"{column}2:{column}50001")
    for name in ("客户", "授权账表", "专业预警", "跟进"):
        book[name].column_dimensions["A"].number_format = "@"
    book.active = book["客户"]


def report_overview(book, today, seen, leads, reviews, service, issues):
    active = [row for row in leads if row[2] > 0]
    # Group open items into conversations. Each original ID remains independently traceable.
    groups = {}
    for row in active:
        cid, kind, _ = row[0].split("|", 2)
        topic = "回款与现金流" if kind in ("现金流", "应收") else kind
        key = (cid, topic, row[8])
        groups.setdefault(key, []).append(row)
    actions = []
    for (_, topic, owner), rows in groups.items():
        first = rows[0]
        due = min((day(d) for row in rows for d in (row[9], row[12]) if d), default=None)
        timing = (
            ("逾期" if due < today else "今日到期" if due == today else "已安排")
            if due
            else "待排期"
        )
        actions.append(
            [
                first[1],
                topic,
                owner,
                due.isoformat() if due else "",
                timing,
                first[6],
                len(rows),
                "、".join(row[0] for row in rows),
                first[2],
            ]
        )
    actions.sort(key=lambda a: (a[3] or "9999-12-31", -a[-1], a[0]))
    sheet(
        book,
        "汇总",
        "统计项 数量 说明",
        [
            ["客户总数", len(seen), f"{today} · 仅本次台账"],
            ["有效线索客户", len({row[0].split("|")[0] for row in active}), "同一客户只计一次"],
            ["待核实", sum(row[3] == "待核实" for row in active), "未经核实不报价"],
            ["确认及跟进中", sum(row[3] in CONFIRMED for row in active), "已确认、方案沟通和报价"],
            ["合并后行动", len(actions), "同户同主题同负责人合并，详见今日行动"],
            ["到期或逾期", sum(a[4] in ("今日到期", "逾期") for a in actions), "优先处理到期事项"],
            ["待分配", sum(a[2] == "待分配" for a in actions), "在跟进表补录负责人"],
            ["履约", len(service), "已购服务另行办理，避免重复推销"],
            ["专业复核", len(reviews), "仅限授权顾问查看，不转发整份工作簿"],
            ["待核查", len(issues), "缺失数据不代表没有风险"],
        ],
    )
    sheet(book, "今日行动", "企业 主题 负责人 最早日期 时效 下一步 事项数 商机编号 最高分", actions)
    sheet(book, "专业复核", "事项编号 企业 事项 负责人 到期日 状态 风险等级 依据 期间", reviews)
    sheet(book, "履约", "事项编号 企业 事项 负责人 到期日 状态", service)


def run(src, out, limit=0, authorized=False, today=None, policy=False):
    today = today or date.today()
    tables = {k: [] for k in FIELDS}
    leads, alerts, issues = [], [], []
    service, reviews = [], []
    if src:
        read_tables(src, tables, authorized, issues)
    else:
        tables["产品库"] = [
            dict(zip(FIELDS["产品库"].split(), [k, v, "", "待机构核实", ""], strict=True))
            for k, v in PRODUCTS.items()
        ]
    products = {r["类别"]: r for r in tables["产品库"]}
    follow = {r["商机编号"]: r for r in tables["跟进"]}
    for state in follow.values():
        if not state["商机编号"] or state["状态"] not in CLOSED | CONFIRMED | {"待核实", "暂停"}:
            raise ValueError("请检查跟进编号和状态")
        if state["状态"] == "暂停" and not state["下次跟进"]:
            raise ValueError("暂停需填写恢复日期")
        if state["下次跟进"]:
            day(state["下次跟进"])
    if policy:
        from urllib.parse import urljoin

        from bs4 import BeautifulSoup

        url = "https://fgk.chinatax.gov.cn/zcfgk/c100027/list.html"
        try:
            page = BeautifulSoup(fetch(url), "html.parser", from_encoding="utf-8")
            items = {
                urljoin(url, a["href"]): a.get_text(strip=True)
                for a in page.select("a[href]")
                if len(a.get_text(strip=True)) >= 12
                and urljoin(url, a["href"]).startswith("https://fgk.chinatax.gov.cn/zcfgk/")
                and "list" not in a["href"]
            }
            if not items:
                raise ValueError()
            issues.extend(["政策待审", title + " " + link] for link, title in items.items())
        except Exception as exc:
            issues.append(
                [
                    "政策更新失败",
                    str(getattr(exc, "code", type(exc).__name__)) + " 请人工核验 " + url,
                ]
            )
    seen = set()
    for item in tables["客户"]:
        code = item["客户编号"]
        if not code or "|" in code or code in seen or not item["企业全称"]:
            raise ValueError("客户编号重复、含竖线或编号、全称缺失")
        seen.add(code)
        if limit and not re.fullmatch("[0-9A-Z]{18}", code):
            issues.append([code, "无18位统一社会信用代码，未外查"])
    online_requested = limit > 0
    token = os.getenv("KXCZ_TYC_TOKEN")
    if limit and not token:
        raise ValueError("未配置天眼查，未查询")
    accounts = {}
    for account in tables["授权账表"]:
        accounts.setdefault(account["客户编号"], []).append(account)
    risks = {}
    for risk in tables["专业预警"]:
        risks.setdefault(risk["客户编号"], []).append(risk)
    for r in tables["客户"]:
        cid = r["客户编号"]

        def emit(
            kind,
            signal,
            hypothesis,
            ask,
            source,
            days=None,
            key="",
            strong=False,
            deadline="",
            *,
            cid=cid,
            r=r,
        ):
            id_ = cid + "|" + kind + "|" + key
            state = follow.get(id_, {})
            stage = state.get("状态") or "待核实"
            prod = products.get(kind, {})
            due = state.get("下次跟进") or r["下次跟进"]
            score = (
                (30 if stage in CONFIRMED else 15)
                + (25 if days is not None and days <= 7 else 15 if days is not None else 0)
                + (20 if strong else 10 if source else 0)
                + (15 if prod.get("产品") else 0)
                + (10 if "决策者" in r["决策角色"].split("、") else 0)
            )
            bought = r["已购服务"].split("、")
            covered = kind in bought or (prod.get("产品") and prod["产品"] in bought)
            owner = state.get("负责人") or prod.get("负责人") or "待分配"
            if stage not in CLOSED and covered and source:
                stage = "已购"
                service.append([id_, r["企业全称"], signal, owner, due or deadline, "履约待办"])
            if stage == "暂停" and day(due) <= today:
                stage = "待核实"
            active = stage not in CLOSED | {"已购", "暂停"}
            if active and not source:
                issues.append([cid, kind + "线索待补来源"])
                stage, active = "待补资料", False
            solution = (
                (prod.get("产品") or "待匹配")
                + " · "
                + ask
                + (" 交付前确认 " + prod["交付条件"] if prod.get("交付条件") else "")
            )
            leads.append(
                [
                    id_,
                    r["企业全称"],
                    score if active else 0,
                    stage,
                    signal,
                    hypothesis,
                    solution,
                    source or "待补来源",
                    owner,
                    due,
                    r["决策角色"] or "待确认",
                    state.get("备注"),
                    deadline,
                ]
            )
            if active and days is not None:
                alerts.append(
                    [
                        id_,
                        signal,
                        "已过期请复核"
                        if days < 0
                        else "7天内"
                        if days <= 7
                        else "15天内"
                        if days <= 15
                        else "30天内"
                        if days <= 30
                        else "90天内",
                    ]
                )
            if active and due and day(due) <= today:
                alerts.append([id_, str(due), "跟进到期"])

        source = r["资料来源"] + " " + r["资料日期"] if r["资料来源"] else ""
        for field, kind, ask in [
            ("经营变化", "经营", "变化是否带来了新的核算工作？"),
            ("关联动态", "关联", "是否涉及关联交易和独立核算？"),
            ("出海动态", "跨境", "实际交易主体和收款方式是什么？"),
        ]:
            if r[field]:
                emit(kind, r[field], "建议核实" + kind + "变化带来的服务需求", ask, source)
        if r["证照到期"]:
            days = (day(r["证照到期"]) - today).days
            if days <= 90:
                emit(
                    "资质",
                    r["资质名称"] + " " + r["证照到期"],
                    "建议核查续期进度",
                    "是否已有新证？",
                    source,
                    days,
                    r["证照到期"],
                    deadline=r["证照到期"],
                )
        for p in tables["日历"]:
            if (
                p["已核验"] != "是"
                or not p["官方依据"]
                or p["地区"] not in ("全国", r["地区"])
                or p["行业"] not in ("全部", r["行业"])
                or not p["地区"]
                or not p["行业"]
            ):
                continue
            d = (day(p["截止日"]) - today).days
            if 0 <= d <= 30:
                emit(
                    "政策",
                    p["事项"] + " " + p["截止日"],
                    "建议确认适用条件",
                    "是否需要协助准备材料？",
                    p["官方依据"],
                    d,
                    p["事项"] + p["截止日"],
                    deadline=p["截止日"],
                )
        if limit and re.fullmatch("[0-9A-Z]{18}", cid):
            limit -= 1
            try:
                for dt, item in set(changes(cid, token)):
                    if 0 <= (today - day(dt)).days <= 90:
                        emit(
                            "工商",
                            dt + " " + item,
                            "建议核实变更影响",
                            "变更后合同和账务是否已同步？",
                            "天眼查822",
                            key=dt + item,
                        )
            except Exception as exc:
                issues.append(
                    [
                        cid,
                        "外查失败 "
                        + (
                            str(exc)
                            if isinstance(exc, RuntimeError) and str(exc).isdigit()
                            else type(exc).__name__
                        ),
                    ]
                )
                limit = 0
            sleep(1)
        elif token and re.fullmatch("[0-9A-Z]{18}", cid) and online_requested:
            issues.append([cid, "未查询，预算耗尽或前次失败"])
        for risk in risks.get(cid, []):
            if not permitted(risk, today):
                issues.append([cid, "跳过预警，授权或期间未确认"])
                continue
            code, period = risk["指标编号"], risk["期间"]
            result, person = risk["复核结果"] or "待复核", risk["复核人"]
            if not code or "|" in code + period or not risk["依据"] or not risk["异常表现"]:
                issues.append([cid, "预警缺少有效指标编号、期间、表现或依据"])
                continue
            if result not in REVIEWS or (result != "待复核" and not person):
                issues.append([cid, "缺少复核人或结果不明确，重新核实"])
                result = "待复核"
            if result in ("已解除", "正常解释"):
                continue
            due = risk["复查日"]
            if due:
                day(due)
            key = "复核|" + sha256((code + "|" + period).encode()).hexdigest()[:16]
            reviews.append(
                [
                    cid + "|" + key,
                    r["企业全称"],
                    risk["异常表现"],
                    person or "待分配",
                    due,
                    result,
                    risk["风险等级"],
                    risk["依据"],
                    period,
                ]
            )
            if result == "确认额外需求" and risk["允许服务建议"] == "是":
                kind = risk["建议类别"]
                if kind not in PRODUCTS or not products.get(kind, {}).get("产品"):
                    issues.append([cid, "顾问建议待补有效产品类别"])
                    continue
                emit(
                    kind,
                    "顾问已核实额外服务需求",
                    f"建议沟通{kind}服务范围",
                    "核实客户意向、交付期限与合同范围。",
                    "顾问复核 " + period,
                    key=key,
                    strong=True,
                )

        for a in accounts.get(cid, []):
            if not permitted(a, today):
                issues.append([cid, "跳过账表，授权或期间未确认"])
                continue

            def match(kind, condition, signal, ask, *, a=a, emit=emit):
                if condition:
                    emit(
                        kind,
                        signal,
                        "建议核查" + kind + "管理需求",
                        ask,
                        "授权账表 " + a["期间"],
                        key=a["期间"],
                        strong=True,
                    )

            try:
                nums = {
                    k: number(v)
                    for k, v in a.items()
                    if k in FIELDS["授权账表"].split()[4:] and k != "辅助账" and v
                }
            except ValueError:
                issues.append([cid, a["期间"] + " 账表数字有误，已跳过本期"])
                continue
            n = nums.__getitem__

            if all(a[k] for k in ("收入", "上期收入", "经营现金流", "上期经营现金流")):
                match(
                    "现金流",
                    n("收入") > n("上期收入") and max(n("经营现金流"), n("上期经营现金流")) < 0,
                    f"收入增长 {n('上期收入'):g} → {n('收入'):g}，两期经营现金流为负 {n('上期经营现金流'):g} → {n('经营现金流'):g}",
                    "是否有季节性垫款或回款延期？",
                )
            if a["收入"] and a["应收"] and a["一年以上应收"]:
                match(
                    "应收",
                    n("收入") > 0 and n("应收") > n("收入") * 0.3 and n("一年以上应收") > 0,
                    f"应收占本期收入 {n('应收') / n('收入'):.1%}，一年以上应收 {n('一年以上应收'):g}",
                    "30%仅作参考，行业账期、期后回款和关联方金额如何？",
                )
            if a["研发投入"]:
                match(
                    "研发",
                    n("研发投入") > 0 and a["辅助账"] == "无",
                    f"研发投入 {a['研发投入']}，明确未建辅助账",
                    "是否有项目立项与工时记录？",
                )
            if a["存货周转率"] and a["上期周转率"]:
                match(
                    "库存",
                    0 <= n("存货周转率") < n("上期周转率") * 0.7,
                    f"周转率下降超30%（{a['上期周转率']} → {a['存货周转率']}）",
                    "是否季节性备货？",
                )
            if a["股东借款余额"]:
                match(
                    "往来",
                    n("股东借款余额") > 0,
                    f"股东借款余额 {a['股东借款余额']}",
                    "用途、期限和还款安排如何？",
                )
    issues.extend([k, "预警未匹配客户"] for k in risks.keys() - seen)
    issues.extend([k, "账表未匹配客户"] for k in accounts.keys() - seen)
    leads.sort(key=lambda row: (-row[2], row[0]))
    if len({row[0] for row in leads}) != len(leads):
        raise ValueError("请合并同一期间或事项重复记录")
    if len({x[0] for x in reviews}) != len(reviews):
        raise ValueError("同一客户、指标及期间只能保留一份最新复核记录")
    book = Workbook()
    book.remove(book.active)
    if src:
        report_overview(book, today, seen, leads, reviews, service, issues)
    sheet(
        book,
        "商机池",
        "商机编号 企业 分数 状态 触发原因 商机 解决方案 依据 负责人 下次跟进 角色 备注 截止日",
        leads,
    )
    sheet(book, "提醒", "商机编号 触发原因 状态", alerts)
    sheet(book, "核查", "客户编号 说明", issues)
    for name, header in FIELDS.items():
        if src:
            break
        sheet(book, name, header, [r.values() for r in tables[name]])
    if not src:
        template_choices(book)
    with out.open("xb") as dest:
        book.save(dest)
    print(
        f"客户 {len(seen)}，有效事项 {sum(row[2] > 0 for row in leads)}，履约 {len(service)}，专业复核 {len(reviews)}，待核查 {len(issues)}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--online", type=int, choices=range(101), default=0)
    parser.add_argument("--authorized", action="store_true")
    parser.add_argument("--policy", action="store_true")
    args = parser.parse_args()
    run(args.input, args.output, args.online, args.authorized, policy=args.policy)
