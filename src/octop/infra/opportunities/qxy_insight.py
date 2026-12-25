"""One approved Qixiangyun 0068 query per section. Never return provider records."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from .qxy_open import _BAD_RESPONSE, _CODE, QxyOpen
from .workbook import LedgerError

_LIMIT = 10


@dataclass(frozen=True)
class _Section:
    title: str
    route: str
    fields: str
    rows: str = "items"  # Empty for a direct array. "list" requires page metadata.
    paged: bool = False
    credit: str = "creditNo"


# Field names identify valid rows. Only typed values explicitly handled in _fact
# may leave this module. E.g. a case number identifies a row but is never returned.
_CATALOG = {
    "annual": _Section(
        "企业年报",
        "annualRpt",
        "reportYear reportDate reportName isInvest isEquityTransfer isExternalGuarantee",
        rows="",
        credit="creditCode",
    ),
    "shareholders": _Section(
        "股东出资",
        "shareholderInvest",
        "holderName holderTypeCode investDate realInvestDate investAmount realInvestAmount historyFlag",
        rows="",
    ),
    "executives": _Section("高管关联企业", "orgManagerAssociateEnt", "shipList", rows=""),
    "managers": _Section(
        "主要人员", "keyPersonnelInfo", "perName position isHistory", credit="creditCode"
    ),
    "branches": _Section(
        "分支机构", "branchInfo", "branchName branchCreditNo branchRegisterNo", rows=""
    ),
    "investments": _Section(
        "对外投资",
        "investmentAbroad",
        "companyName investmentRatio busiStartDate cancelDate revokeDate historyFlag ipoFlag",
        rows="investmentDetails",
    ),
    "pledges": _Section(
        "股权出质",
        "equityPledgeInfo",
        "stkPawnDate stkPawnRegdate stkPawnStatus stkPawnRegno",
        credit="creditCode",
    ),
    "tax_a": _Section("A类纳税人", "taxpayerLevelA", "levelAOfYear", rows=""),
    "abnormal": _Section(
        "经营异常名录",
        "exceptionList",
        "enterDate dropDate enrolNmLstDt emgrtnNmLstDt enterReason enrolNmLstOrigofincd",
    ),
    "serious": _Section(
        "严重违法失信名单",
        "seriousIllegalBlackInfo",
        "illegalTime enterDropDate illegalReason isHistory",
    ),
    "tax_illegal": _Section(
        "税务重大违法", "taxBigIllegal", "illegalType illegalFact punishmentContent checkOrgan"
    ),
    "tax_abnormal": _Section(
        "税务非正常户",
        "taxUnNormalInfo",
        "noticeDate judgeDate taxPersonStatus judgeReason isHistory",
    ),
    "tax_arrears": _Section(
        "欠税公告", "oweTaxInfo", "oweTaxesNotice oweTaxType oweTaxAmount currentOweAmount"
    ),
    "judgments": _Section(
        "裁判文书", "judgmentDoc", "caseNo judgmentDate releaseDate caseYear", paged=True
    ),
    "cases": _Section("立案公告", "caseInfo", "caseNo courtDate startTime endTime", paged=True),
    "hearings": _Section(
        "开庭公告",
        "courtAnnouncementInfo",
        "caseNumber publishTime courtTime yearDate isHistory",
        paged=True,
        credit="creditCode",
    ),
    "freezes": _Section(
        "司法股权冻结",
        "judicialEquityFreeze",
        "freezeStartTime freezeEndTime baseCaseNumber isHistory",
        rows="list",
        paged=True,
        credit="creditCode",
    ),
    "dishonest": _Section("失信信息", "dishonestyInfo", "caseNo caseDate noticeDate"),
    "execution": _Section("失信执行信息", "executeInfo", "caseNo caseDate executionBasisNo"),
    "restricted": _Section(
        "限制高消费", "limitHighConsumerInfo", "caseNo caseDate publishDate", rows=""
    ),
    "penalties": _Section(
        "行政处罚",
        "administrationPenalty",
        "punishDate punishEndDate penaltyAmount punishBookNo isHistoryPunish",
    ),
    "licenses": _Section(
        "行政许可",
        "administrativeLicense",
        "licenseDate licenseStartDate licenseEndDate licenseAcquisitionDate validityStart validityEnd licenseName isHistoryInfo",
    ),
    "certificates": _Section(
        "资质证书", "certificateInfo", "startDate endDate licenseName isHistory", paged=True
    ),
    "bids": _Section(
        "招投标（近30天）",
        "bidInfo",
        "publishTime projectNo bidRole",
        rows="list",
        paged=True,
        credit="creditCode",
    ),
    "patents": _Section("专利信息", "patentInfo", "patentType applyNo authorizeDate", paged=True),
    "patent_status": _Section(
        "专利法律状态", "patentLawStatus", "legalStatus authorizeNo", paged=True
    ),
    "trademarks": _Section(
        "商标信息", "trademarkInfo", "applyDate applyYear applyRegNo tradeTagStatus", paged=True
    ),
    "copyrights": _Section(
        "软件著作权", "softwareCopyright", "publishDate registerNo softwareName", paged=True
    ),
    "websites": _Section("域名备案", "websiteInfo", "approveDate icpNumber", paged=True),
}
SECTIONS: dict[str, str] = {key: spec.title for key, spec in _CATALOG.items()}

_DATES = {
    "reportDate": "年报日期",
    "investDate": "认缴日期",
    "realInvestDate": "实缴日期",
    "busiStartDate": "开业日期",
    "cancelDate": "注销日期",
    "revokeDate": "吊销日期",
    "stkPawnDate": "公示日期",
    "stkPawnRegdate": "登记日期",
    "enterDate": "列入日期",
    "dropDate": "移除日期",
    "enrolNmLstDt": "列入日期",
    "emgrtnNmLstDt": "移除日期",
    "illegalTime": "列入日期",
    "enterDropDate": "移除日期",
    "noticeDate": "公告日期",
    "judgeDate": "判定日期",
    "oweTaxesNotice": "公告日期",
    "judgmentDate": "裁判日期",
    "releaseDate": "发布日期",
    "courtDate": "开庭日期",
    "startTime": "立案日期",
    "endTime": "结束日期",
    "publishTime": "发布日期",
    "courtTime": "开庭日期",
    "freezeStartTime": "冻结开始日期",
    "freezeEndTime": "冻结结束日期",
    "caseDate": "立案日期",
    "publishDate": "发布日期",
    "punishDate": "处罚日期",
    "punishEndDate": "处罚结束日期",
    "licenseDate": "获证日期",
    "licenseStartDate": "有效期起",
    "licenseEndDate": "有效期止",
    "licenseAcquisitionDate": "获证日期",
    "validityStart": "有效期起",
    "validityEnd": "有效期止",
    "startDate": "发证日期",
    "endDate": "有效期止",
    "authorizeDate": "授权日期",
    "applyDate": "申请日期",
    "approveDate": "批准日期",
}
_YEARS = {
    "reportYear": "年报年度",
    "levelAOfYear": "纳税年度",
    "caseYear": "案件年份",
    "yearDate": "公告年份",
    "applyYear": "申请年份",
}
_FLAGS = {
    "isHistory": "历史记录",
    "historyFlag": "历史记录",
    "isHistoryPunish": "历史记录",
    "isHistoryInfo": "历史记录",
    "isInvest": "对外投资或购股",
    "isEquityTransfer": "股权转让",
    "isExternalGuarantee": "对外担保",
    "ipoFlag": "被投资企业上市",
}
_AMOUNTS = {
    "investAmount": "认缴额（万元）",
    "realInvestAmount": "实缴额（万元）",
    "penaltyAmount": "罚款额（万元）",
    "oweTaxAmount": "欠税合计",
    "currentOweAmount": "本次欠税余额",
}
_TAX_TYPES = {
    "增值税",
    "消费税",
    "企业所得税",
    "个人所得税",
    "城市维护建设税",
    "资源税",
    "房产税",
    "城镇土地使用税",
    "土地增值税",
    "印花税",
    "车船税",
    "契税",
    "环境保护税",
}


def _date(value: str) -> str:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[T ][0-9:.+-]{5,25}Z?)?", value):
        return ""
    try:
        return datetime.fromisoformat(value).date().isoformat()
    except ValueError:
        return ""


def _patent_notice(value: str) -> dict[str, str]:
    # The provider serializes a history array inside a string. A historical
    # notice is not evidence of the patent's current validity.
    try:
        notices = json.loads(value)
    except (ValueError, RecursionError):
        return {}
    if not isinstance(notices, list):
        return {}
    result: dict[str, str] = {}
    for notice in notices:
        if not isinstance(notice, dict) or not isinstance(notice.get("notice_date"), str):
            continue
        day = _date(notice["notice_date"])
        if day > result.get("最近公告日期", ""):
            result = {"最近公告日期": day}
            state = notice.get("law_state")
            if state in ("授权", "公开", "公布", "专利权的终止", "专利权的转移", "实质审查的生效"):
                result["公告事项"] = state
    return result


def _fact(spec: _Section, row: dict[str, Any], index: int) -> dict[str, Any]:
    fact: dict[str, Any] = {"序号": index}
    identified = False
    for key in spec.fields.split():
        value = row.get(key)
        if value is None or value == "":
            continue
        if key == "shipList":
            if not isinstance(value, list) or any(
                not isinstance(x, dict) or not isinstance(x.get("associateEnt"), str) for x in value
            ):
                raise LedgerError(_BAD_RESPONSE)
            fact["关联记录数"] = len(value)
            identified = True
            continue
        if not isinstance(value, str):
            raise LedgerError(_BAD_RESPONSE)
        if key in _DATES:
            if parsed := _date(value):
                fact[_DATES[key]] = parsed
        elif key in _YEARS:
            if re.fullmatch(r"(?:19|20)[0-9]{2}", value):
                fact[_YEARS[key]] = value
        elif key in _FLAGS:
            if value in ("1", "0", "是", "否"):
                fact[_FLAGS[key]] = "是" if value in ("1", "是") else "否"
        elif key in _AMOUNTS:
            if re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,8})?", value):
                if key in ("oweTaxAmount", "currentOweAmount"):
                    unit = row.get("oweTaxUnit")
                    if unit in ("元", "万元"):
                        fact[f"{_AMOUNTS[key]}（{unit}）"] = value
                else:
                    fact[_AMOUNTS[key]] = value
        elif key == "oweTaxType":
            if value in _TAX_TYPES:
                fact["税种"] = value
        elif key == "investmentRatio":
            if re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,16})?%?", value):
                fact["投资比例（原值）"] = value
        elif key == "legalStatus":
            fact.update(_patent_notice(value))
            identified |= bool(value.strip())
        elif key == "patentType":
            if value in (
                "中国外观设计专利",
                "中国实用新型专利",
                "中国发明专利",
                "发明",
                "实用新型",
                "外观设计",
            ):
                fact["专利类型"] = value
        else:
            # This is a documented marker only. Never copy identifiers or free text.
            identified |= bool(value.strip())
    if not identified and len(fact) == 1:
        raise LedgerError(_BAD_RESPONSE)
    return fact


def _check_subject(row: dict[str, Any], code: str, key: str) -> None:
    value = row.get(key)
    if value not in (None, "", code):
        raise LedgerError("企享云返回的主体代码不一致或已脱敏，请人工核对。")


def _records(
    data: dict[str, Any] | list[Any], spec: _Section, code: str
) -> tuple[list[Any], int, bool]:
    if not spec.rows:
        if not isinstance(data, list):
            raise LedgerError(_BAD_RESPONSE)
        return data, len(data), False
    if not isinstance(data, dict):
        raise LedgerError(_BAD_RESPONSE)
    for key in ("creditCode", "creditNo"):
        _check_subject(data, code, key)
    rows = data.get(spec.rows)
    # exceptionList documents "items", but its published example uses this name.
    if spec.route == "exceptionList" and spec.rows not in data:
        rows = data.get("abnormalOperation")
    if not isinstance(rows, list) or (spec.paged and len(rows) > _LIMIT):
        raise LedgerError(_BAD_RESPONSE)
    if spec.rows == "list":
        meta = data.get("page")
        if (
            not isinstance(meta, dict)
            or any(type(meta.get(k)) is not int for k in ("pageIndex", "pageSize", "totalRecords"))
            or meta["pageIndex"] != 1
            or meta["pageSize"] != _LIMIT
        ):
            raise LedgerError(_BAD_RESPONSE)
        total = meta["totalRecords"]
    elif "total" not in data:
        return rows, len(rows), spec.paged
    else:
        total = data["total"]
        if isinstance(total, str) and re.fullmatch(r"[0-9]{1,10}", total):
            total = int(total)
    if type(total) is not int or not len(rows) <= total <= 9_999_999_999 or (total and not rows):
        raise LedgerError(_BAD_RESPONSE)
    return rows, total, False


def inspect_section(client: QxyOpen, code: str, section: str) -> dict[str, Any]:
    """Fetch a single first page or one non-paged list. No retries or implicit lookups."""
    if not isinstance(code, str) or not _CODE.fullmatch(code):
        raise LedgerError("未取得完整信用代码，未查询尽调信息。")
    if not isinstance(section, str) or section not in _CATALOG:
        raise LedgerError("请选择一项已支持的企享云尽调信息。")
    spec = _CATALOG[section]
    params = {spec.credit: code}
    if spec.paged:
        params.update(pageIndex="1", pageSize=str(_LIMIT))
    if section == "bids":
        end = date.today()
        params.update(
            pubStartDate=(end - timedelta(days=29)).isoformat(), pubEndDate=end.isoformat()
        )
    data = client._query("/v2/insight/" + spec.route, params, allow_empty=True)
    if data is None:
        return {"total": 0, "complete": True, "facts": []}
    rows, total, page_only = _records(data, spec, code)
    facts = []
    for i, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise LedgerError(_BAD_RESPONSE)
        # Shareholder, affiliate and investee codes must never be treated as the subject.
        if section in ("annual", "tax_abnormal", "tax_arrears"):
            _check_subject(row, code, "creditCode")
        if section == "tax_illegal":
            _check_subject(row, code, "taxNumber")
        fact = _fact(spec, row, i)
        if i <= _LIMIT:
            facts.append(fact)
    report: dict[str, Any] = {
        "total": total,
        "complete": not page_only and len(facts) == total,
        "facts": facts,
    }
    if page_only:
        report["count_scope"] = "page"
    return report
