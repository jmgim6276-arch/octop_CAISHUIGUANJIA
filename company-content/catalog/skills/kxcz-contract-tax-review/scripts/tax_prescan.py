#!/usr/bin/env python3
"""tax_prescan.py — 合同涉税审查触发词预扫脚本

独立可跑·不依赖主 agent 输入合同路径 → 输出 _税务预扫清单.md
强/弱触发分列 + 同句去重 + 模板句折叠

强触发（H15 5 类）：命中即 5 档短路判定
弱触发：进入常规评分扣分

机械活脚本扛·主 agent 只做语义确认（grep 命中≠触发）
"""
import argparse
import re
import sys
from pathlib import Path

# 强触发关键词（H15 5 类）
# 设计原则：每类含两层——元语言词汇（审计报告用语）+ 自然语言合同句式（真实合同写法）。
# 预扫是第一道网，宁可多报候选交主 agent 语义确认（±15 行），不可漏检。
H15_PATTERNS = {
    "H15-1 阴阳合同": [
        # 元语言层
        r"阴阳合同", r"两套账", r"价格拆分", r"对赌补偿.*未约定", r"转让定价.*明显偏低",
        # 自然语言层：备案价/实际价分离表述
        r"实际成交价", r"工商登记价",
        r"(另行|单独).{0,8}(签署|签订|备案)", r"备案(合同|价格|价).{0,12}(仅供|用于|以)",
        r"(真实|实际).{0,6}(价格|价款).{0,10}(为准|另|高于|不同于)",
    ],
    "H15-2 虚开发票": [
        # 元语言层
        r"三流不一致", r"无真实业务", r"空壳企业", r"循环虚开", r"虚开金额",
        r"为他人.*开具.*与实际.*不符", r"让他人.*开具.*与实际.*不符",
        r"介绍他人.*开具.*与实际.*不符",
        # 自然语言层：三流分离句式（代付/代收/指定第三方收付款但发票照开）
        r"(货款|款项|价款|租金|服务费).{0,15}(由|向|支付给).{0,4}(第三方|丙方|另一方|指定.{0,6}公司|其他.{0,6}公司|代.{0,4}方)",
        r"(租金|货款|款项|价款|服务费).{0,6}支付至.{0,14}(账户|公司|中心)",
        r"代(甲|乙|丙|他)方?(向|支付|收|付)", r"(委托|指定).{0,8}(第三方|另一方|其他方).{0,10}(支付|收款|代付|代收)",
        r"发票.{0,12}(开具给|抬头为).{0,10}(非|不是|第三方|丙方)",
    ],
    "H15-3 非法税负转嫁": [
        # 元语言层
        r"包税条款", r"含税价未拆分", r"含税包干", r"代付税款", r"税后价", r"全部税费由.*承担",
        # 自然语言层：一切/所有/相关/全部税费 X 方承担（最常见包税写法；中间可插长列举）
        r"(一切|所有|相关|全部|各项).{0,4}税费.{0,40}(均|皆|一概|一律)?(由|归|应?由).{0,14}(单方|一方|甲|乙|丙|买|卖|出租|承租|发包|承包|转让|受让|委托|受托|第三).{0,6}方?(负担|承担|缴纳|负责|缴)",
        r"(含|包括).{0,6}(对方|另一方|出租方|卖方|转让方).{0,8}(应缴|应纳|法定).{0,4}(税费|税).{0,8}(由|亦由|也由)",
        r"(不含|免却|免除).{0,6}(对方|另一方).{0,6}(任何)?税费",
    ],
    "H15-4 跨境协定缺失": [
        # 元语言层
        r"跨境.*未.*税收协定", r"受益所有人未确认", r"中间控股.*实质经营",
        r"未签.*APA", r"未签.*预约定价",
        # 自然语言层：跨境支付句式（境外主体+款项名目）
        r"(向|支付给|付至).{0,4}(境外|国外|香港|澳门|新加坡|开曼|BVI|海外).{0,10}(公司|企业|主体|方|个人|控股)",
        r"(境外|国外|海外|香港|新加坡).{0,10}(公司|企业|控股|主体).{0,10}(支付|收取|取得|获得)",
        r"(特许权使用费|技术转让费|股息|红利|利息|服务费|咨询费).{0,15}(支付|汇).{0,8}(至|给|到).{0,8}(境外|国外|海外)",
    ],
    "H15-5 转让定价缺失": [
        # 元语言层
        r"关联交易.*缺.*独立交易", r"关联债资比.*超.*2:1", r"关联债资比.*超.*5:1",
        r"无同期资料", r"关联担保.*未识别", r"不适用独立交易原则",
        r"集团内关联.*定价.*协商",
        # 自然语言层：关联关系+协商/优惠定价句式（裸关联词不报——需与定价语境同现）
        r"(鉴于|因).{0,20}(关联|集团|控股|母子|兄弟).{0,30}(协商|约定|优惠|友好).{0,15}(确定|价格|定价|租金|费用|利率)",
        r"(关联公司|关联方|关联企业|同一集团|集团内|实际控制人|控股公司|母公司|子公司|兄弟公司).{0,40}(协商|约定|优惠|偏低|低价|减免|豁免|无偿|一元|壹元|优惠价)",
        r"(低于|优惠于).{0,8}(市场|行情|公允|独立交易).{0,6}(价格|价|租金|利率|费率)",
        r"(价款|价格|租金|费用|利率).{0,10}(由双方|经双方|双方)?(友好|协商|自行).{0,6}(商定|确定|约定).{0,10}(不|无需).{0,8}(参照|参考|依据|按).{0,8}(市场|公允|独立交易)",
    ],
}

# 弱触发关键词（扣分池）
WEAK_PATTERNS = {
    "印花税未约定": [r"印花税未约定", r"印花税.*漏报"],
    "契税纳税时点": [r"契税.*纳税义务发生时间.*未", r"契税.*未约定"],
    "发票类型未约定": [r"发票类型.*未约定", r"专票.*普票.*未约定"],
    "价外费用未拆分": [r"价外费用.*未拆分"],
    "个税代扣未约定": [r"代扣.*未约定", r"个税.*代扣.*未"],
    "关联交易税务调整": [r"关联交易.*税务调整.*未约定"],
    "跨境汇率": [r"跨境.*汇率.*未约定", r"汇率约定不明"],
    "建安发票备注": [r"建筑服务发票.*备注", r"建安发票.*备注栏"],
    "免租期房产税": [r"免租期.*房产税.*未"],
    "股权/股票标的": [r"股权.*股票.*未明确", r"标的不明.*股权.*股票"],
    "送红股/转增股本": [r"送红股.*未", r"资本公积转增.*未"],
    "多渠道发薪": [r"两处以上.*所得.*未", r"多渠道发薪"],
    "终止 vs 解除": [r"终止.*解除.*未区分"],
    "非居民股息": [r"非居民.*股息.*未", r"外籍个人.*股息.*未"],
    "跨境借款预提税": [r"跨境.*借款.*预提税.*未"],
    "软件三歧途": [r"软件.*著作权.*未约定", r"软件.*许可.*销售.*服务.*未"],
    "关联方成本分摊": [r"关联方.*成本分摊.*未", r"共同开发.*未约定"],
    "超线利息": [r"关联方.*借款.*利率.*未", r"债资比例.*未"],
    "对赌税务定性": [r"对赌.*税务定性.*未", r"对赌.*补偿.*未约定"],
    "到手价条款": [r"到手价"],
}

# 模板句折叠关键词（提示主 agent 不要被模板句诱导）
TEMPLATE_PATTERNS = [
    r"本合同适用法律.*中华人民共和国",
    r"本合同自.*签署之日起生效",
    r"本合同一式.*份",
    r"未尽事宜.*另行协商",
]


def read_contract(path: str) -> str:
    """读合同文本（支持 .txt / .md / .docx / .pdf）——坏文件给可读错误，不裸抛异常"""
    p = Path(path)
    if not p.exists():
        sys.exit(f"文件不存在: {path}")
    suffix = p.suffix.lower()
    if suffix == ".docx":
        try:
            from docx import Document
        except ImportError:
            sys.exit("需要 python-docx：pip install python-docx")
        try:
            doc = Document(p)
        except Exception as e:
            sys.exit(f"docx 文件损坏或不是有效 docx（{e.__class__.__name__}）：{p}\n"
                     f"若为旧版 .doc 或其他格式，请先另存为 .docx / .txt")
        return "\n".join(par.text for par in doc.paragraphs)
    elif suffix == ".pdf":
        try:
            import pdfplumber
        except ImportError:
            sys.exit("需要 pdfplumber：pip install pdfplumber")
        try:
            with pdfplumber.open(p) as pdf:
                return "\n".join(page.extract_text() or "" for page in pdf.pages)
        except Exception as e:
            sys.exit(f"pdf 文件损坏或不是有效 pdf（{e.__class__.__name__}）：{p}")
    else:
        try:
            return p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            # 二进制/非 utf-8 却顶着 .txt/.md 后缀——常见为改名的 docx 或 GBK 编码
            head = p.read_bytes()[:4]
            if head[:2] == b"PK":
                sys.exit(f"该文件是 zip/docx 结构却顶着 {suffix} 后缀：{p}\n请改回 .docx 后缀")
            try:
                return p.read_text(encoding="gb18030")
            except UnicodeDecodeError:
                sys.exit(f"文件不是可读文本（utf-8/gb18030 均失败）：{p}\n"
                         f"若是 Word/PDF 导出的异常文件，请先转存纯文本 .txt 再跑")


def find_hits(text: str, patterns: dict) -> dict:
    """按模式字典扫描文本，返回每类命中行号列表。

    双层扫描：① 单行匹配 ② 3 行块窗口（换行切断的长句式，如
    「一切税费，……\n……均由乙方承担」跨行包税句——块拼接后按空白归一再匹配）。
    块按 3 行步进不重叠，避免同一句被多个窗口重复报；块命中锚点取块内首个非空行。
    """
    lines = text.split("\n")
    hits = {}
    for label, regexes in patterns.items():
        hits[label] = []
        # 层1：单行
        for i, line in enumerate(lines, 1):
            for r in regexes:
                if re.search(r, line):
                    hits[label].append((i, line.strip()[:120], r))
                    break
        # 层2：句段窗口——先按空行/条款标题分块，块内拼接全部行再匹配
        # （固定 3 行步进会把跨行长句从中间切开，包税句典型跨 2-3 行+插入语）
        for seg_lines, seg_start in iter_segments(lines):
            joined = "".join(l.strip() for l in seg_lines)
            if not joined:
                continue
            for r in regexes:
                if re.search(r, joined):
                    anchor = next((k for k, l in enumerate(seg_lines) if l.strip()), 0)
                    hits[label].append((seg_start + anchor, joined[:120], r))
                    break
        # 收敛：段命中的锚点行号吸收其后 3 行内的单行命中（同一跨行句的两条记录合一）
        if hits[label]:
            merged = []
            for lineno, text, pat in sorted(hits[label]):
                if merged and lineno - merged[-1][0] <= 3 and len(text) <= len(merged[-1][1]):
                    continue  # 段命中（更长）已覆盖此单行命中
                merged.append((lineno, text, pat))
            hits[label] = merged
    return hits


def iter_segments(lines: list):
    """把行列表切成句段：空行或条款标题行（第X条/一、二、）为界。
    yields (段内行列表, 段首行号-1)。段不重叠，同一跨行句必在同一段内。"""
    CLAUSE_HEAD = re.compile(r"^\s*(第[一二三四五六七八九十百\d]+条|[一二三四五六七八九十]+、|\d+[\.、])")
    seg, start = [], 1
    for i, line in enumerate(lines, 1):
        if (not line.strip() or CLAUSE_HEAD.match(line)) and seg:
            yield seg, start - 1
            seg, start = [], i
        if line.strip():
            if not seg:
                start = i
            seg.append(line)
    if seg:
        yield seg, start - 1


def deduplicate(hits: dict) -> dict:
    """同句去重：相同原文只保留首个"""
    deduped = {}
    for label, items in hits.items():
        seen = set()
        unique = []
        for lineno, text, pattern in items:
            if text not in seen:
                seen.add(text)
                unique.append((lineno, text, pattern))
        deduped[label] = unique
    return deduped


def detect_templates(text: str) -> list:
    """模板句折叠检测"""
    lines = text.split("\n")
    templates = []
    for i, line in enumerate(lines, 1):
        for r in TEMPLATE_PATTERNS:
            if re.search(r, line):
                templates.append((i, line.strip()[:120], r))
                break
    return templates


def write_output(h15_hits: dict, weak_hits: dict, templates: list, output: str):
    """写出预扫清单 markdown"""
    out = []
    out.append("# 税务预扫清单\n")
    out.append("> 由 tax_prescan.py 机械生成，主 agent 须做语义确认（grep 命中≠触发）\n\n")

    out.append("## 一、强触发命中（H15 候选·待语义确认）\n\n")
    any_h15 = False
    for label, items in h15_hits.items():
        if items:
            any_h15 = True
            out.append(f"### {label}（{len(items)} 处）\n\n")
            for lineno, text, pattern in items[:20]:  # 每类最多展示 20 处
                out.append(f"- L{lineno} `{text}` (模式 `{pattern}`)\n")
            if len(items) > 20:
                out.append(f"- ... 其余 {len(items)-20} 处略\n")
            out.append("\n")
    if not any_h15:
        out.append("_未命中 H15 候选_\n\n")

    out.append("## 二、弱触发命中（扣分池）\n\n")
    any_weak = False
    for label, items in weak_hits.items():
        if items:
            any_weak = True
            out.append(f"- **{label}**（{len(items)} 处）\n")
            for lineno, text, pattern in items[:5]:
                out.append(f"  - L{lineno} `{text}`\n")
            if len(items) > 5:
                out.append(f"  - ... 其余 {len(items)-5} 处略\n")
    if not any_weak:
        out.append("_未命中弱触发_\n\n")

    out.append("## 三、模板句折叠（仅供参考·不计入评分）\n\n")
    if templates:
        for lineno, text, pattern in templates[:10]:
            out.append(f"- L{lineno} `{text}`\n")
    else:
        out.append("_未检测到模板句_\n")

    Path(output).write_text("".join(out), encoding="utf-8")
    print(f"[OK] 预扫完成，强触发 {sum(len(v) for v in h15_hits.values())} 处，"
          f"弱触发 {sum(len(v) for v in weak_hits.values())} 处，"
          f"模板句 {len(templates)} 处")
    print(f"[OK] 清单写入 {output}")


def main():
    parser = argparse.ArgumentParser(description="合同涉税审查触发词预扫")
    parser.add_argument("contract", help="合同文件路径（.txt/.md/.docx/.pdf）")
    parser.add_argument("--output", "-o", default="_税务预扫清单.md",
                        help="输出文件路径（默认 _税务预扫清单.md）")
    args = parser.parse_args()

    text = read_contract(args.contract)
    h15_hits = find_hits(text, H15_PATTERNS)
    weak_hits = find_hits(text, WEAK_PATTERNS)
    h15_hits = deduplicate(h15_hits)
    weak_hits = deduplicate(weak_hits)
    templates = detect_templates(text)

    write_output(h15_hits, weak_hits, templates, args.output)


if __name__ == "__main__":
    main()
