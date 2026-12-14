"""Portable opportunity workbook. Run only in the owner's private workspace."""

import argparse
import os
import re
import json
from datetime import date
from pathlib import Path
from time import sleep
from urllib.request import Request, build_opener, HTTPRedirectHandler
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment

FIELDS = {
    "客户": "客户编号 企业全称 行业 地区 资料来源 资料日期 经营变化 资质名称 证照到期 关联动态 出海动态 已购服务 决策角色 下次跟进",
    "授权账表": "客户编号 期间 授权依据 授权到期 收入 上期收入 经营现金流 上期经营现金流 应收 一年以上应收 研发投入 辅助账 存货周转率 上期周转率 股东借款余额",
    "产品库": "类别 产品 报价 交付条件 负责人",
    "日历": "事项 地区 行业 截止日 官方依据 已核验",
    "跟进": "商机编号 状态 负责人 下次跟进 备注 记录日期",
}
PRODUCTS = dict(
    zip(
        "经营 资质 关联 跨境 现金流 应收 研发 库存 往来 政策 工商".split(),
        "财务外包 证照续期 关联交易梳理 跨境财税咨询 业财诊断 回款管理 研发辅助账 库存清查 往来清理 合规托管 工商变更复核".split(),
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
        ws.row_dimensions[idx].height = 47
    for cell in ws[1]:
        cell.fill = PatternFill("solid", fgColor="13546B")
        cell.font = Font(color="FFFFFF", bold=True)
        ws.column_dimensions[cell.column_letter].width = (
            42 if cell.value in ["触发原因", "商机", "解决方案", "依据", "备注", "官方依据"] else 23
        )
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = ws.dimensions


def run(src, out, limit=0, authorized=False, today=None, policy=False):
    today = today or date.today()
    tables = {k: [] for k in FIELDS}
    if src:
        wb = load_workbook(src, read_only=True, keep_links=False)
        for name, header in FIELDS.items():
            rows = wb[name].iter_rows()
            if [c.value for c in next(rows)] != header.split():
                raise ValueError(name + "表头不匹配")
            for row in rows:
                if any(c.data_type == "f" for c in row):
                    raise ValueError("请粘贴为值")
                vals = [str(c.value).strip() if c.value is not None else "" for c in row]
                if any(vals):
                    tables[name].append(dict(zip(header.split(), vals)))
        wb.close()
    else:
        tables["产品库"] = [
            dict(zip(FIELDS["产品库"].split(), [k, v, "", "待机构核实", ""]))
            for k, v in PRODUCTS.items()
        ]
    products = {r["类别"]: r for r in tables["产品库"]}
    follow = {r["商机编号"]: r for r in tables["跟进"]}
    leads, alerts, issues = [], [], []
    if policy:
        from bs4 import BeautifulSoup
        from urllib.parse import urljoin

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
    for r in tables["客户"]:
        cid = r["客户编号"]

        def emit(kind, signal, hypothesis, ask, source, days=None, key="", strong=False):
            id_ = cid + "|" + kind + "|" + key
            state = follow.get(id_, {})
            stage = state.get("状态") or "待核实"
            prod = products.get(kind, {})
            due = state.get("下次跟进") or r["下次跟进"]
            score = (
                (30 if stage == "已确认" else 15)
                + (25 if days is not None and days <= 7 else 15 if days is not None else 0)
                + (20 if strong else 10 if source else 0)
                + (15 if prod.get("产品") else 0)
                + (10 if "决策者" in r["决策角色"].split("、") else 0)
            )
            active = (
                stage not in ("成交", "失单", "排除")
                and kind not in r["已购服务"].split("、")
                and (not prod.get("产品") or prod["产品"] not in r["已购服务"].split("、"))
            )
            if not active:
                stage = stage if stage in ("成交", "失单", "排除") else "已购"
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
                    state.get("负责人") or prod.get("负责人"),
                    due,
                    r["决策角色"] or "待确认",
                    state.get("备注"),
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
                        else "30天内",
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
            if days <= 30:
                emit(
                    "资质",
                    r["资质名称"] + " " + r["证照到期"],
                    "建议核查续期进度",
                    "是否已有新证？",
                    source,
                    days,
                    r["证照到期"],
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
        for a in accounts.get(cid, []):
            if (
                not authorized
                or not a["授权依据"]
                or not a["授权到期"]
                or day(a["授权到期"]) < today
                or not a["期间"]
            ):
                issues.append([cid, "跳过账表，授权或期间未确认"])
                continue

            def match(kind, condition, signal, ask):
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

            def n(k):
                return float(a[k].replace(",", ""))

            if all(a[k] for k in ("收入", "上期收入", "经营现金流", "上期经营现金流")):
                match(
                    "现金流",
                    n("收入") > n("上期收入") and max(n("经营现金流"), n("上期经营现金流")) < 0,
                    "收入增长，两期经营现金流为负",
                    "是否有季节性垫款或回款延期？",
                )
            if a["收入"] and a["应收"] and a["一年以上应收"]:
                match(
                    "应收",
                    n("收入") > 0 and n("应收") > n("收入") * 0.3 and n("一年以上应收") > 0,
                    "应收超收入30%且存在长账龄余额",
                    "行业账期及关联方金额是多少？",
                )
            if a["研发投入"]:
                match(
                    "研发",
                    n("研发投入") > 0 and a["辅助账"] == "无",
                    "有研发投入且明确未建辅助账",
                    "是否有项目立项与工时记录？",
                )
            if a["存货周转率"] and a["上期周转率"]:
                match(
                    "库存",
                    n("存货周转率") < n("上期周转率") * 0.7,
                    "周转率下降超30%",
                    "是否季节性备货？",
                )
            if a["股东借款余额"]:
                match(
                    "往来", n("股东借款余额") > 0, "存在股东借款余额", "用途、期限和还款安排如何？"
                )
    issues.extend([k, "账表未匹配客户"] for k in accounts.keys() - seen)
    leads.sort(key=lambda l: (-l[2], l[0]))
    if len(set(l[0] for l in leads)) != len(leads):
        raise ValueError("请合并同一期间或事项重复记录")
    book = Workbook()
    book.remove(book.active)
    sheet(
        book,
        "商机池",
        "商机编号 企业 分数 状态 触发原因 商机 解决方案 依据 负责人 下次跟进 角色 备注",
        leads,
    )
    sheet(book, "提醒", "商机编号 触发原因 状态", alerts)
    sheet(book, "核查", "客户编号 说明", issues)
    for name, header in FIELDS.items():
        if src:
            break
        sheet(book, name, header, [r.values() for r in tables[name]])
    with out.open("xb") as dest:
        book.save(dest)
    print(f"客户 {len(seen)}，商机 {len(leads)}，提醒 {len(alerts)}，待核查 {len(issues)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--online", type=int, choices=range(101), default=0)
    parser.add_argument("--authorized", action="store_true")
    parser.add_argument("--policy", action="store_true")
    args = parser.parse_args()
    run(args.input, args.output, args.online, args.authorized, policy=args.policy)
