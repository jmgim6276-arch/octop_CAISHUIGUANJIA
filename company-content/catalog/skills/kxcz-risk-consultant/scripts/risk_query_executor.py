#!/usr/bin/env python3
"""
风险查询执行器：协调图谱查询与卡片库搜索（双路并行）

代码只做纯查询：图谱命中即返回 graph（代码不判断适用性），
链完整性与业务语境核对、打分搜索候选取舍均由AI层按SKILL.md执行。

双路并行原则：图谱与卡片库是互补召回源，不是二选一。
- 图谱负责高相关命中（信号精确入口）；卡片库搜索由AI层保全面召回。
- 无论graph/fallback/none，返回值都附 seed_keywords + card_hits
  （场景关键词重叠预筛的卡片直达候选），AI必须执行卡片库搜索并与图谱结果合并去重。

信号入口与图谱实体表对齐：
- config/signal_patterns.yaml 的键必须是图谱"风险触发信号"实体名，启动时自动校验，
  未对齐键告警跳过；图谱高频信号无人工入口时自动生成保守全名正则兜底。
- 卡片库搜索关键词 = jieba分词；fallback结果与种子关键词一并返回，AI层做语义终裁（卡片库搜索总是执行，双路并行）。
"""

import re
from pathlib import Path
from typing import Dict, List, Any, Optional, Tuple
from .risk_kuzu_client import RiskKuzuClient
from .risk_card_searcher import RiskCardSearcher

try:
    import jieba
except ImportError:
    jieba = None

try:
    import yaml
except ImportError:
    yaml = None

SKILL_ROOT = Path(__file__).parent.parent
SIGNAL_PATTERNS_FILE = SKILL_ROOT / "config" / "signal_patterns.yaml"


class RiskQueryExecutor:
    """风险查询执行器"""

    BEHAVIOR_PATTERNS = {
        "虚开发票": ["虚开", "代开.*发票"],
        "现金支付采购款": ["现金.*采购", "无票.*采购"],
        "未及时确认收入": ["收入.*不入账", "收入.*延迟", "挂账.*不确认"],
        "虚增工资": ["虚增.*工资", "虚列.*工资"],
        "多列费用": ["多列.*费用", "超标.*列支"],
    }

    def __init__(self, kb_path: Optional[str] = None):
        self.kb_path = kb_path
        self.client = None
        self.searcher = None
        self._signal_cache = None
        self._signal_registry: List[Tuple[str, List[re.Pattern]]] = []
        self._scene_index: Optional[List] = None
        self.startup_warnings: List[str] = []

    def _init_client(self):
        if self.client is None:
            self.client = RiskKuzuClient(self.kb_path)
            self._load_signal_registry()
            self._load_jieba_lexicon()

    def _init_searcher(self):
        if self.searcher is None:
            self.searcher = RiskCardSearcher()

    # ---------- 信号入口（yaml对齐 + 高频自动 + fuzzy兜底） ----------

    def _load_signal_registry(self):
        """加载信号正则表：yaml人工入口（校验与图谱实体对齐）+ 高频信号自动入口"""
        graph_signals = set(self._load_graph_signals())
        registry: List[Tuple[str, List[re.Pattern]]] = []

        if yaml is not None and SIGNAL_PATTERNS_FILE.exists():
            mapping = yaml.safe_load(SIGNAL_PATTERNS_FILE.read_text(encoding="utf-8")) or {}
            for sig_name, patterns in mapping.items():
                if sig_name not in graph_signals:
                    self.startup_warnings.append(
                        f"信号入口'{sig_name}'不在图谱实体表中，已跳过（请核对实体名）")
                    continue
                compiled = []
                for p in patterns or []:
                    try:
                        compiled.append(re.compile(p))
                    except re.error as e:
                        self.startup_warnings.append(f"信号'{sig_name}'正则无效: {p} ({e})")
                if compiled:
                    registry.append((sig_name, compiled))

        covered = {name for name, _ in registry}
        rows = self.client.query(
            "MATCH (c:风险卡片)-[:包含]->(s:风险触发信号) "
            "RETURN s.name, count(c) ORDER BY count(c) DESC LIMIT 20")
        for row in rows:
            name = row[0]
            if name in covered or len(name) < 4:
                continue
            registry.append((name, [re.compile(re.escape(name))]))

        self._signal_registry = registry
        for w in self.startup_warnings:
            print(f"⚠️  {w}")

    def _load_jieba_lexicon(self):
        """把知识库术语喂给jieba用户词典：卡片标签/行业/场景关键词+图谱实体名，
        根治行业词（直播/主播/留抵退税等）被切碎导致的语义丢失"""
        if jieba is None:
            return
        words = set()
        # 1. 卡片库：关键标签(strip#)、适用企业类型、场景关键词短句、图谱信号关键词
        #    （场景词多为问句，超长词喂 jieba 无意义——只取 ≤10 字的短截段，
        #     长场景词的召回由 card_hits 的整句字符重叠负责）
        cards_dir = self._cards_dir()
        for f in cards_dir.glob("RC-*.md"):
            try:
                text = f.read_text(encoding="utf-8")
            except Exception:
                continue
            for tag in re.findall(r'#([一-龥A-Za-z0-9]{2,12})', text):
                words.add(tag)
            for kw in re.findall(r'\*\*场景关键词\*\*[：:]\s*(.+)', text):
                for seg in re.split(r'[、，,；;]', kw):
                    seg = seg.strip()
                    if 2 <= len(seg) <= 10:
                        words.add(seg)
                    elif len(seg) > 10:
                        # 长场景词滑窗切 bigram 片段喂词表（保留分词信号）
                        for i in range(len(seg) - 1):
                            words.add(seg[i:i + 2])
        # 2. 图谱实体名（信号/行为，整词提升入口匹配）
        for label in ["风险触发信号", "风险行为"]:
            try:
                rows = self.client.query(f"MATCH (n:{label}) RETURN n.name")
                for r in rows:
                    if r and r[0] and 2 <= len(r[0]) <= 12:
                        words.add(r[0])
            except Exception:
                pass
        for w in words:
            jieba.add_word(w, 10000)

    def extract_signal(self, question: str) -> Optional[str]:
        """单信号视图（兼容旧调用）：多信号结果的第一个"""
        hits = self.extract_signals(question)
        return hits[0] if hits else None

    def extract_signals(self, question: str, top_k: int = 5) -> List[str]:
        """多信号收集：registry 全部命中保留 + fuzzy 多档补足 top_k。
        单信号 first-hit-wins 会让"福利用途进项没转出"被近邻信号截胡——
        信号实体高度碎片化（1247个信号 99% 挂单卡），多信号各带回自己的
        卡池合并（见 execute），才是双路召回的图谱侧正确形态。
        fuzzy 取 top5：信号同义词族常 3-5 个并存且各挂不同的卡（"价外"族
        5 个信号各挂不同的卡），实测 top4 仍会把挂正确卡的族内成员挤出榜外
        （"价外收费挂往来科目"挂 RC-008 但 hit_sum 低于族内其他 4 个）。
        top5 由 AI 层按业务语境从多卡池里终裁——代码多带候选，语义判断不
        越位；多信号池合并去重后卡池通常 5-8 张，仍在 AI 核对负荷内。"""
        self._init_client()
        hits: List[str] = []
        for sig_name, patterns in self._signal_registry:
            if any(rx.search(question) for rx in patterns):
                hits.append(sig_name)
        # registry 命中后仍用 fuzzy 补族内同义信号：registry 的正则入口只覆盖
        # 人工配置的信号，同义词族其他成员（挂不同卡）要靠 fuzzy 带回——
        # 实测"销售的商品未按售价确认收入"（registry命中）会占位挤掉 fuzzy
        # 找到的"价外收费挂往来科目"，两源合并去重才是完整入口。
        # 顺序：fuzzy 的核心词强命中排前（registry 正则常是宽泛词如"销售的商品"，
        # fuzzy 高分信号词级对齐更精准），registry 命中殿后补池
        # fuzzy 取 top12：信号同义词族常 3-5 个并存且各挂不同的卡，盲区治理
        # 加 12 档以容纳更多同义/同族信号（2026-09-19 升 k=8 → 12），实测
        # 单强判别词信号（暂估级，df≤0.1%）常被"多通用词共现"弱相关信号挤到
        # 6-8 位，截 8 会再次漏——k=12 多带 4 档候选给 AI 层终裁，合并去重后
        # 卡池 12-15 张仍在核对负荷内
        fuzzy = self._match_signal_fuzzy_multi(question, k=12)
        hits = fuzzy + [s for s in hits if s not in fuzzy]
        # registry 精确命中不受 top_k 截断：正则命中是强入口，fuzzy 只是近邻
        # 补足——实测"跨年度应付工资754万未发放"（registry命中）被 5 个
        # "纳税调整"族 fuzzy 噪声挤出 [:5]，截断只应作用于 fuzzy 侧。
        # fuzzy 侧截断后 registry 命中全部保留（命中数本身受人工正则规模约束）。
        fuzzy_top = [s for s in hits[:top_k] if s in set(fuzzy)]
        # fuzzy 8 档全保留（不止截 top_k）：单强判别词信号（暂估级，df≤0.1%）
        # 常被"多通用词共现"的弱相关信号挤到 6-8 位，截 5 会再次漏它——
        # 这正是取 k=8 的意义，截断反而白取。AI 层按业务语境终裁。
        return fuzzy + [s for s in hits if s not in set(fuzzy)]

    def _load_graph_signals(self) -> List[str]:
        """从图谱加载全部信号实体名（懒加载缓存；不经过_load_signal_registry避免递归）"""
        if self._signal_cache is None:
            try:
                if self.client is None:
                    self.client = RiskKuzuClient(self.kb_path)
                rows = self.client.query("MATCH (n:风险触发信号) RETURN n.name")
                self._signal_cache = [r[0] for r in rows if r and r[0]]
            except Exception:
                self._signal_cache = []
        return self._signal_cache

    @staticmethod
    def _longest_common_run(a: str, b: str) -> int:
        """最长连续公共子串长度（O(len(a)*len(b))，两串均短）"""
        best = 0
        for i in range(len(a)):
            for j in range(len(b)):
                k = 0
                while i + k < len(a) and j + k < len(b) and a[i + k] == b[j + k]:
                    k += 1
                best = max(best, k)
        return best

    def _match_signal_fuzzy(self, question: str, min_score: float = 0.6) -> Optional[str]:
        """图谱信号表模糊匹配（单信号视图，兼容旧调用）：见 _match_signal_fuzzy_multi"""
        multi = self._match_signal_fuzzy_multi(question, k=1, min_score=min_score)
        return multi[0] if multi else None

    def _match_signal_fuzzy_multi(self, question: str, k: int = 2,
                                  min_score: float = 0.42) -> List[str]:
        """图谱信号表模糊匹配·多档：词级覆盖率打分，返回 top-k 信号名。

        打分演进（2026-08-22 多形态全卡测试驱动，B/C 形态盲区 83%/86%）：
        - 旧式 = 字符覆盖率 × 长度权重，8 字以下信号被长度权重惩罚过重
          （"价外收费挂往来科目" cov=0.33 得分 0.17，真命中被压死）
        - 新式 = jieba 词级覆盖（信号词被问题包含即计分）+ 字符覆盖兜底取 max——
          口语问法与信号措辞常"词同序不同"（问题"销售商品价外费用" vs 信号
          "价外收费挂往来科目"），词级匹配比字符级更贴近语义
        硬门槛保留：≥3字连续公共子串（拦'条件/满足/申请'类散字误配）；
        min_score 0.6→0.42：多形态测试实测真命中的新式分数分布 0.4-0.7，
        旧门槛把口语形态全拦在门外（这是 B/C 盲区主因）。取 k 档而非单最
        高分，配合信号碎片化现实（同义信号族挂不同卡，top4 覆盖实测族宽）。"""
        if jieba is None:
            return []
        q_words = set(w for w in jieba.lcut(question) if len(w) >= 2)
        q_chars = set(question)
        # 信号名做子串级对齐而非依赖 jieba 分词：_load_jieba_lexicon 把图谱
        # 实体名整词喂进了用户词典，信号"价外收费挂往来科目"被切成单个
        # 12 字整词，与问题词"价外费用"整词不等→词级打分全灭（实测 RC-008
        # 因此召回失败）。子串判定：信号含问题词（或反之）即命中，语义上
        # "价外费用"确实是"价外收费挂往来科目"的子概念。
        q_word_strs = [w for w in q_words]
        # 核心二字组：问题词的 2 字滑窗（"价外费用"→价外/外费/费用；2 字词
        # 如"暂估/留抵"本身即一组直接入）。
        # 判别力来源：'价外'这种专业二字组只出现在同族信号里，'费用'这类泛组
        # 出现在成百个信号里——含核心 bigram 的信号按含组数加分，把同分噪声
        # （预提费用/销售费用率，只共享泛组'费用'）压下去。2 字词直入是实测
        # 修的洞：'暂估应付跨年未取得发票'里'暂估'恰是唯一判别词，旧逻辑只从
        # ≥3字词取滑窗导致专业组为空、门槛第三轨失效（正确信号被3字硬门槛拦死）
        core_bigrams = set()
        for w in q_word_strs:
            if len(w) >= 3:
                for i in range(len(w) - 1):
                    core_bigrams.add(w[i:i + 2])
            elif len(w) == 2:
                core_bigrams.add(w)

        # bigram 判别力按全库频率分档（IDF 思想，替代手工枚举泛组表——
        # 实测'发票'仅出现于 3% 信号却因不在手工泛组表被当专业组，给
        # '退税前突击取得发票'双重加分压过了唯一强判别词'暂估'(0.1%)）：
        # 出现率 ≥4% = 泛组（费用 4.5%）只做破序不做主分；
        # ≤1% = 强判别组（暂估 0.1%/留抵 0.2%/跨年 0.6%）进主分与门槛第三轨；
        # 中间带（发票 3%）= 弱判别组，主分减半，不参与门槛放宽。
        all_signals = self._load_graph_signals()
        bg_doc_freq = {}
        for b in core_bigrams:
            bg_doc_freq[b] = sum(1 for s in all_signals if b in s)
        n_sigs = max(len(all_signals), 1)

        def bg_tier(b: str) -> str:
            """bigram 判别力分档：pro(强)/mid(中)/generic(泛)"""
            rate = bg_doc_freq.get(b, 0) / n_sigs
            if rate >= 0.04:
                return "generic"
            if rate <= 0.01:
                return "pro"
            return "mid"

        def sub_hit(sig: str) -> float:
            """问题词与信号名的子串包含命中数（强于词级对齐，弱于整词相等）"""
            n = 0
            for w in q_word_strs:
                if len(w) >= 3 and (w in sig or any(
                        sig[i:i + 2] in w or w[:2] in sig[i:i + 4]
                        for i in range(max(1, len(sig) - 2)))):
                    n += 1
            return n

        def word_hit(w: str) -> float:
            """词命中分：整词=1；首2字或尾2字或共享核心字与问题词对齐=0.5
            （jieba 把同词根切成'收费/费用'两种词形——首尾2字比对覆盖大部分，
            单字核心字（费/税/票）兜住'收费~费用'这类首尾都不等的同根词）。
            泛词降权：'销售/商品/费用/收入/企业'等高频泛词命中只值 0.5——
            它们出现在成百个信号里，无区分度（'销售的商品未按售价确认收入'
            曾靠 销售+商品 两个泛词拿 2.0 压过'价外收费挂往来科目'的核心词
            '价外'）；核心业务词（价外/留抵/视同销售级）才值 1.0。
            尾2字泛尾豁免：'销项税额/进项税额'是不同税概念，仅共享泛尾'税额'
            不得算对齐——实测'进项税额21万没认证'给每个含'…销项税额'信号
            尾对齐+泛bigram连击 4.0 分，把'长期留抵进项大于销项'（2.5）挤出
            前10。首2字对齐（'进项~进项'）不受影响。"""
            GENERIC = {"销售", "商品", "费用", "收入", "企业", "公司", "缴纳",
                       "申报", "处理", "问题", "相关", "情况", "业务", "税额"}
            GENERIC_TAILS = {"税额", "费用", "收入", "税种"}  # 泛尾：仅尾对齐不得分
            w_chars = set(w)
            if w in q_words:
                base = 1.0
            else:
                tail_hit = any(qw[-2:] == w[-2:] for qw in q_words)
                head_hit = any(qw[:2] == w[:2] for qw in q_words)
                core_hit = any(len(set(qw) & w_chars & set("费税票款账")) >= 2
                               for qw in q_words)
                if w[-2:] in GENERIC_TAILS:
                    # 泛尾只认 head/core 对齐（'进项税额'~'进项转出'走head）。
                    # core 要求 ≥2 个核心字：单'税'字会连通'进项税额'与
                    # '销项税额'这对不同概念（实测绕过豁免让销项族霸榜）
                    base = 0.5 if (head_hit or core_hit) else 0.0
                else:
                    base = 0.5 if (head_hit or tail_hit or core_hit) else 0.0
            if w in GENERIC:
                base = min(base, 0.5)
            return base

        scored = []
        # 专业二字组集合（供门槛第三轨复用）：频率分档 ≤1% 的强判别组，
        # 它们与信号的共现本身就是强证据（暂估/留抵级）
        pro_bigrams = {b for b in core_bigrams if bg_tier(b) == "pro"}
        for sig in all_signals:
            chars = set(sig)
            if len(chars) < 4:
                continue
            # 连续子串门槛三轨：①子串命中≥1（问题词真包含于信号）放宽到2字
            # ②问题与信号共享专业二字组（暂估/留抵级，非泛组）放宽到2字——
            # 实测"暂估应付跨年未取得发票"与信号"暂估成本汇算未补凭证"仅有
            # "暂估"2字连续公共子串，3字硬门槛把唯一正确信号拦在门外，榜首
            # 反被只共享泛词'发票/取得'的"退税前突击取得发票"占据；
            # ③无上述强证据保持3字硬门槛（拦'条件/满足/申请'类散字误配）
            sub_n = sub_hit(sig)
            share_pro = any(b in sig for b in pro_bigrams)
            min_run = 2 if (sub_n >= 1 or share_pro) else 3
            if self._longest_common_run(sig, question) < min_run:
                continue
            s_words = [w for w in jieba.lcut(sig) if len(w) >= 2]
            if not s_words and sub_n == 0:
                continue
            uniq = set(s_words) if s_words else {sig}
            # bigram 命中按频率分档计分（IDF 思想）：强判别组（≤1%，暂估/留抵
            # 级）主分 1.0/组——jieba 用户词典把信号实体切成整词条后 uniq 仅
            # 1 元素，词级分全灭的信号只剩 bigram 通道，强组不经 0.5 稀释才能
            # 压过共享中频词（发票 3%）的噪声；中频组（1%-4%，发票/取得级）
            # 减半；泛组（≥4%，费用级）仅破序。三档实测校准于真实样本：
            # '暂估应付跨年未取得发票'的强组'暂估'(0.1%)曾败给噪声共享的
            # '发票/取得'（旧手工泛组表漏枚举，被当专业组双重加分）。
            pro_hits = sum(1.0 for b in core_bigrams
                           if bg_tier(b) == "pro" and b in sig)
            bigram_hits = sum(
                0.5 if bg_tier(b) == "generic" else
                (0.5 if bg_tier(b) == "mid" else 1.0)
                for b in core_bigrams if b in sig)
            hit_sum = sum(word_hit(w) for w in uniq) + sub_n * 0.75 \
                + bigram_hits * 0.5 + pro_hits
            # 双轨入围：①高覆盖（口语全句复述信号）②核心词共现（hit_sum≥1.0，
            # 如"价外费用"族——问题与信号只共享核心业务词，覆盖率低语义近）。
            # 轨②治"业务视角问法 vs 记账视角信号"的措辞鸿沟。排序键 =
            # hit_sum 主 + 覆盖次。AI 层终裁卡池。
            char_cov = len(chars & q_chars) / len(chars)
            denom = max(len(uniq), 1)
            word_cov = hit_sum / denom
            if word_cov >= min_score or hit_sum >= 1.0:
                scored.append((round(hit_sum, 3) + word_cov, sig))
        scored.sort(reverse=True)
        return [s for _, s in scored[:k]]

    def extract_behavior(self, question: str) -> Optional[str]:
        """从用户描述中提取风险行为"""
        for behavior, patterns in self.BEHAVIOR_PATTERNS.items():
            for pattern in patterns:
                if re.search(pattern, question):
                    return behavior
        return None

    # ---------- 全景扫描模式（宽泛排查意图） ----------
    # 路由原则：意图判断在 AI 层（本仓代码不做适用性判断的铁律同样适用于模式路由）——
    # execute() 的 scan_intents 参数由 AI 按 SKILL.md 判定后显式传入；本类只提供
    # scan_overview() 聚合骨架。代码层不做正则硬判（曾试过：'挂靠交社保有什么风险'
    # 被'有什么…风险'模式劫持进全景模式，误伤单点深挖——意图路由天然是语义问题）。
    # 信号词法兜底仅拦"零信息量"问句（问题里除功能词外无任何业务词），属保守降级。
    # 依据：RC-493 场景关键词与真实用户问法（"排查下公司税务风险""帮我做个税务体检"）。
    # 宽泛问题走打分硬搜会在 521 张卡里乱抓（实测：种子词只剩"想要/排查"，
    # top1 得分 13/100 且漏掉方法论锚点卡）——正确的答案是"全景清单"而非"最像的5张卡"。
    SCAN_INTENT_PATTERNS = [
        re.compile(p) for p in [
            r'(排查|自查|体检|检查一遍|查一遍|扫一遍|梳理|摸底|盘点|扫描).{0,12}(税|风险|合规)|'
            r'(税务|公司|企业).{0,4}(体检|排查|自查)',
            r'(全面|整体|全税种|全业务).{0,8}(排查|自查|检查|扫描|摸底)',
            r'风险(清单|盘点|摸底|扫描)',
        ]
    ]
    # 41 种历史类别名 → 13 类标准类别（归一映射，防"成本费用扣除"/"成本费用扣除风险"分裂计数）
    SCAN_CATEGORY_ALIASES = {
        "成本费用扣除": "成本费用扣除风险", "成本费用风险": "成本费用扣除风险",
        "税前扣除风险": "成本费用扣除风险",
        "税收优惠合规": "税收优惠政策合规风险", "税收优惠滥用风险": "税收优惠政策合规风险",
        "税收优惠合规风险": "税收优惠政策合规风险",
        "适用税率税目风险": "适用税率/税目风险", "税目税率适用风险": "适用税率/税目风险",
        "资产税务处理": "资产税务处理风险",
        "关联交易": "关联交易风险", "关联交易转让定价风险": "关联交易风险",
        "申报缴纳程序": "申报缴纳程序风险", "申报合规风险": "申报缴纳程序风险",
        "申报程序合规风险": "申报缴纳程序风险", "征管程序风险": "申报缴纳程序风险",
        "扣缴义务风险": "扣缴义务履行风险", "扣缴义务": "扣缴义务履行风险",
        "代扣代缴风险": "扣缴义务履行风险",
        "收入确认": "收入确认风险",
        "发票管理": "发票管理风险", "发票违规风险": "发票管理风险",
        "发票与账簿管理风险": "发票管理风险",
    }
    # 13 类标准类别的清单分区标题（其余长尾类别并入"其他"区，不硬塞）
    SCAN_CATEGORY_ORDER = [
        "收入确认风险", "成本费用扣除风险", "进项税额抵扣风险", "发票管理风险",
        "适用税率/税目风险", "纳税义务发生时间风险", "税收优惠政策合规风险",
        "资产税务处理风险", "关联交易风险", "企业重组税务风险",
        "扣缴义务履行风险", "申报缴纳程序风险", "其他税种特有风险",
    ]
    # 方法论锚点卡：全景排查"怎么做"的卡片（自查步骤/风险源识别），scan 模式置顶返回
    # 2026-08-28 全库重编号（772→634 连续）后 493/494 → 448/449，映射表见
    # knowledge_base/rc_renumber_map.json
    SCAN_ANCHOR_CARDS = ["RC-2026-448", "RC-2026-449"]

    def _is_scan_intent(self, question: str) -> bool:
        """零信息量兜底：无信号/行为词 + 剥离排查类功能词后无业务词 + 命中排查类句式。
        AI 层未显式传 scan_intents 时才用；语义级的宽泛判断（"我们做电商的，
        帮我们梳理下风险"）由 AI 判定后传参，代码不猜。"""
        if self.extract_signals(question) or self.extract_behavior(question):
            return False
        # 排查类功能词（体检/排查/摸底等）表达"要做什么"而非"业务是什么"——
        # 剥掉后仍有词（行业/对象/异常），说明是带上下文的单点问题，交 AI 判定
        scan_words = ("排查", "自查", "体检", "检查一遍", "查一遍", "扫一遍", "梳理",
                      "摸底", "盘点", "扫描", "全面", "整体", "全税种", "全业务", "清单",
                      "税务", "公司", "企业", "风险", "合规", "帮", "我", "做个", "个",
                      "想要", "想", "需要", "一下", "请", "能", "会不会", "有没有")
        stripped = question
        for w in scan_words:
            stripped = stripped.replace(w, "")
        if self._extract_keywords(stripped):  # 还有业务词 → 不是零信息量，交 AI 判定
            return False
        return any(p.search(question) for p in self.SCAN_INTENT_PATTERNS)

    def scan_overview(self) -> Dict[str, Any]:
        """全景扫描骨架：按标准 13 类聚合全库，返回每类卡片数/高危数/高频信号。
        数据源用图谱（一次聚合查询）；图谱不可用时降级为读索引文件。"""
        self._init_client()
        categories: Dict[str, Dict[str, Any]] = {}
        try:
            rows = self.client.query(
                "MATCH (c:风险卡片) RETURN c.id, c.name, c.risk_category, c.risk_level")
            for cid, name, cat, level in rows:
                cat = self.SCAN_CATEGORY_ALIASES.get(cat, cat)
                bucket = categories.setdefault(
                    cat, {"cards": 0, "high_risk": 0, "high_risk_samples": []})
                bucket["cards"] += 1
                if level and "高" in str(level):
                    bucket["high_risk"] += 1
                    if len(bucket["high_risk_samples"]) < 3:
                        bucket["high_risk_samples"].append(f"{cid} {name}")
        except Exception as e:
            print(f"⚠️  图谱聚合失败，降级读索引: {e}")
            categories = {}
        if not categories:  # 降级：读 risk_cards_index.json
            import json
            idx_file = self._cards_dir().parent / "risk_index" / "risk_cards_index.json"
            if idx_file.exists():
                for card in json.loads(idx_file.read_text(encoding="utf-8")).get("cards", []):
                    cat = self.SCAN_CATEGORY_ALIASES.get(
                        card.get("risk_category", ""), card.get("risk_category", ""))
                    bucket = categories.setdefault(
                        cat, {"cards": 0, "high_risk": 0, "high_risk_samples": []})
                    bucket["cards"] += 1
                    if "高" in str(card.get("risk_level", "")):
                        bucket["high_risk"] += 1
                        if len(bucket["high_risk_samples"]) < 3:
                            bucket["high_risk_samples"].append(
                                f"{card.get('id')} {card.get('name')}")

        ordered = []
        for cat in self.SCAN_CATEGORY_ORDER:
            if cat in categories:
                ordered.append((cat, categories.pop(cat)))
        # 长尾类别（含"税务稽查应对风险"等 14 类历史命名）并入"其他专项"
        if categories:
            merged = {"cards": 0, "high_risk": 0, "high_risk_samples": []}
            for cat, bucket in sorted(categories.items()):
                merged["cards"] += bucket["cards"]
                merged["high_risk"] += bucket["high_risk"]
                merged["high_risk_samples"].extend(bucket["high_risk_samples"])
                merged.setdefault("sub_categories", []).append(f"{cat}({bucket['cards']}张)")
            ordered.append(("其他专项风险（稽查应对/跨境/行业特定等）", merged))

        anchors = []
        for aid in self.SCAN_ANCHOR_CARDS:
            f = self._cards_dir() / f"{aid}.md"
            if f.exists():
                m = re.search(r'^name:\s*(.+)$', f.read_text(encoding="utf-8"), re.M)
                anchors.append({"id": aid, "name": m.group(1).strip() if m else aid})
        return {"mode": "scan", "categories": ordered, "anchors": anchors}

    def execute(self, question: str, scan_intents: Optional[bool] = None) -> Dict[str, Any]:
        """执行风险查询：图谱精确命中，卡片库保全面召回（双路并行，AI层终裁）。

        scan_intents：全景扫描模式开关，由 AI 层按 SKILL.md 意图判定后显式传入
        （True=用户要全景排查而非单点深挖）。None=未表态，仅零信息量问句兜底进扫描。
        扫描模式返回 mode=scan 的全景骨架（13类聚合+锚点卡）。"""
        result = {
            "source": "none",
            "results": [],
            "signal": None,
            "behavior": None,
            "graph_skipped_reason": None,
            "seed_keywords": []
        }

        is_scan = scan_intents if scan_intents is not None else self._is_scan_intent(question)
        if is_scan:
            result.update(self.scan_overview())
            return result

        signals = self.extract_signals(question)
        behavior = self.extract_behavior(question)
        signal = signals[0] if signals else None
        result["signal"] = signal
        result["signals"] = signals  # 多信号全列表（合并卡池的依据）
        result["behavior"] = behavior

        # 路径1：图谱查询（无结果时降级；结果适用性与链完整性由AI层按SKILL.md核对）
        try:
            self._init_client()
            graph_results = []
            seen_keys = set()
            if signals:
                # 多信号池合并去重：一个问题的多个信号词各带回自己的因果链
                for sig in signals:
                    for item in self.client.find_risk_by_signal(sig):
                        key = (item.get("behavior"), item.get("signal"))
                        if key not in seen_keys:
                            seen_keys.add(key)
                            graph_results.append(item)
            elif behavior:
                graph_results = self.client.find_causal_chain(behavior)

            if graph_results:
                result["source"] = "graph"
                result["results"] = self._rank_graph_results(graph_results, question)
                result["seed_keywords"] = self._extract_keywords(question)
                # 双路并行：graph命中也附卡片直达候选，AI层继续搜卡片库保全面召回
                result["card_hits"] = self._card_hits_by_scene(question)
                # 三路并行：graph命中也跑打分搜索（scored_hits 字段）——
                # 实测 fuzzy 放宽后 graph 命中率升高，反而屏蔽了打分搜索路
                # （'福利费采购专票'问题 graph 命中 5 个错信号，正确卡
                # RC-003 靠打分 41 分原本能召回）。打分结果不进 results
                # （那是 graph 因果链的位置），单独放 scored_hits 供 AI 合并
                try:
                    self._init_searcher()
                    scored = self.searcher.search(result["seed_keywords"][:6], max_results=5)
                    if scored:
                        result["scored_hits"] = [
                            {"id": m.card_id, "name": m.name, "score": m.score}
                            for m in scored]
                except Exception as e:
                    print(f"⚠️  graph路打分搜索失败: {e}")
                return result
            result["graph_skipped_reason"] = "empty"
        except Exception as e:
            result["graph_skipped_reason"] = "error"
            print(f"⚠️  图谱查询失败: {e}")

        # 路径2：卡片库搜索（结果+种子关键词一并返回，AI层语义终裁；双路并行见SKILL.md）
        try:
            self._init_searcher()
            keywords = self._extract_keywords(question)
            if signal:
                keywords.insert(0, signal)
            if behavior:
                keywords.insert(0, behavior)
            result["seed_keywords"] = keywords

            scored = self.searcher.search(keywords, max_results=5)  # 打分搜索（卡片库路）
            if scored:
                result["source"] = "fallback"  # 历史标识保留（SKILL.md/测试口径依赖）；语义=打分搜索命中
                # 统一dict结构（graph路results也是dict）——曾直接放RiskCardMatch对象，
                # 下游json.dumps直接TypeError；content全文太大不进返回值，AI按id/name Read卡片
                result["results"] = [
                    {"id": m.card_id, "name": m.name, "risk_level": m.risk_level,
                     "risk_category": m.risk_category, "score": m.score,
                     "matched_fields": m.matched_fields}
                    for m in scored]
                # 阈值28：打分搜索首命中分低于此=关键词只在"全文"字段擦中、场景词未命中，
                # 召回质量弱（实测"食堂饭菜"类无关问题得11分、真实场景通常≥28），
                # 提示AI层优先扩展Grep而不是直接采信
                if getattr(scored[0], "score", 99) < 28:
                    result["fallback_low_confidence"] = True  # 同上，字段名兼容保留
                if len(scored) < 5:
                    result["fallback_thin"] = True
        except Exception as e:
            print(f"⚠️  卡片库搜索失败: {e}")

        # 双路并行：无论fallback/none，都附卡片直达候选（AI层与图谱/搜索结果合并去重）
        result["card_hits"] = self._card_hits_by_scene(question)
        return result

    @staticmethod
    def _cards_dir() -> Path:
        """卡片库目录：本skill自带"""
        return SKILL_ROOT / "knowledge_base" / "risk_cards"

    def _card_hits_by_scene(self, question: str, top_n: int = 15) -> List[Dict[str, str]]:
        """卡片直达候选（双路并行的卡片库路输入）：每卡"场景关键词"与问题做
        双轨打分（2026-08-28 真实问法测试驱动升级，与筹划仓 query_executor 对齐）：
        轨1（旧）= 字符覆盖率≥0.6——"照卡面问"仍最准；
        轨2（新）= 词组交集 + 卡名字符交集——口语/短问下场景词覆盖常落在 0.5x
        被拦（实测"卖公司车要交税吗"对场景词"处置公司旧车要交增值税吗"覆盖
        0.58 差线 0.02，三路全盲）；轨2 = jieba 问题词与场景词的子串包含命中
        （词级对齐，"公司旧车"∈"处置公司旧车…"）+ 卡片名与问题的字符交集占比，
        ≥0.34 入围（≈卡名 1/3 字符被问题覆盖或 2 个词包含命中）。
        top_n=15：轨1保前8配额，轨2补足（实测目标卡常排 9-15）。"""
        if self._scene_index is None:
            self._scene_index = []
            for f in self._cards_dir().glob("RC-*.md"):
                try:
                    text = f.read_text(encoding="utf-8")
                except Exception:
                    continue
                kw_match = re.search(r'\*\*场景关键词\*\*[：:]\s*(.+)', text)
                if not kw_match:
                    continue
                # 长度上限28：RC卡场景词多为完整问句（11-16字占大头，最长20+字），
                # 此前10字上限把 521 张卡中 405 张的场景词全数过滤——card_hits
                # 对其整体失明。重叠打分按"场景词字符被问题覆盖"计算，长场景词
                # 不会被短问题虚高误配（覆盖率除以场景词自身长度）
                kws = [seg.strip() for seg in re.split(r'[、，,；;]', kw_match.group(1))
                       if 2 <= len(seg.strip()) <= 28]
                name_match = re.search(r'^name:\s*(.+)$', text, re.M)
                card_name = name_match.group(1).strip() if name_match else f.stem
                self._scene_index.append((f.stem, card_name, kws))
        q_chars = set(question)
        q_words = ([w for w in jieba.lcut(question) if len(w) >= 2]
                   if jieba is not None else [])
        GENERIC = {"风险", "问题", "公司", "企业", "税务", "怎么", "怎么办",
                   "要交税", "交税", "有没有", "会不会", "注意"}
        track1, track2 = [], []
        for card_id, card_name, kws in self._scene_index:
            best = 0.0
            for kw in kws:
                kchars = set(kw)
                if len(kchars) < 2:
                    continue
                overlap = len(kchars & q_chars) / len(kchars)
                if overlap > best:
                    best = overlap
            if best >= 0.6:
                track1.append((best, card_id, card_name))
                continue
            # 轨2：问题词被场景词/卡名包含（词级对齐，泛词减权）+ 卡名字符交集
            word_n = sum(0.5 if w in GENERIC else 1.0 for w in q_words
                         if any(w in kw or kw in w for kw in kws if len(kw) >= 3))
            name_cov = len(set(card_name) & q_chars) / max(len(set(card_name)), 1)
            score2 = word_n * 0.4 + name_cov
            if score2 >= 0.25:
                track2.append((score2, card_id, card_name))
        track1.sort(reverse=True)
        track2.sort(reverse=True)
        if len(track1) >= 8:
            merged = track1[:8] + [t for t in track2
                                   if t[1] not in {x[1] for x in track1}][:top_n - 8]
        else:
            merged = (track1 + [t for t in track2
                                if t[1] not in {x[1] for x in track1}])[:top_n]
        return [{"id": cid, "name": name} for _, cid, name in merged]

    def _rank_graph_results(self, graph_results: List[Dict], question: str) -> List[Dict]:
        """graph结果按卡片名/信号名与问题词表的交集数排序（替代存储顺序）"""
        q_words = set(self._extract_keywords(question))
        q_chars = set(question)

        def score(item: Dict) -> int:
            s = 0
            for card in item.get("cards", []):
                card_name = card.get("card_name", "")
                s += sum(2 for w in q_words if w in card_name)
                s += len(set(card_name) & q_chars)
            sig = item.get("signal", "")
            s += sum(2 for w in q_words if w in sig)
            return s

        return sorted(graph_results, key=score, reverse=True)

    def _extract_keywords(self, question: str) -> List[str]:
        stopwords = {"怎么", "如何", "什么", "哪些", "哪个", "我们", "公司", "企业",
                     "的", "了", "吗", "呢", "啊", "吧", "有", "要", "在", "是",
                     "有没有", "会不会", "风险", "自查", "检查", "合规", "问题", "需要",
                     "税务", "注意", "后果", "什么", "上要", "下要", "还要", "怎么办", "说下"}
        if jieba is not None:
            words = [w.strip() for w in jieba.lcut(question)]
        else:
            words = re.findall(r'[一-龥a-zA-Z0-9]+', question)
        return [w for w in words if len(w) > 1 and w not in stopwords][:12]

    def close(self):
        if self.client:
            self.client.close()
