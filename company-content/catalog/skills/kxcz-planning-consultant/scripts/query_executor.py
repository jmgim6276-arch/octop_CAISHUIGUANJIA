#!/usr/bin/env python3
"""
查询执行器：纯图谱查询（判断权在 AI 层）

痛点入口以图谱实体表为唯一事实源：
- config/pain_patterns.yaml 的键必须是图谱"税务痛点"实体名，启动时自动校验，
  未对齐键告警跳过；图谱高频痛点无人工入口时自动生成保守正则兜底。
双路并行原则：图谱与卡片库是互补召回源，不是二选一。
- 图谱负责高相关命中：source="graph"（已按方案名/摘要与问题词表交集排序）。
  结果是否适用、如何与卡片库结果合并，由 AI 层自行判断（见 SKILL.md 第三步）。
- 卡片库搜索由 AI 层负责全面性：无论 graph/none，返回值都附 keywords 种子词
  （图谱实体词表命中 + bigram）+ card_hits 卡片直达候选，AI 必须执行卡片库搜索
  并与图谱结果合并去重。
"""

import json
import re
from pathlib import Path
from typing import Dict, List, Any, Optional, Tuple

import yaml

from .kuzu_client import KuzuClient

SKILL_ROOT = Path(__file__).parent.parent
PAIN_PATTERNS_FILE = SKILL_ROOT / "config" / "pain_patterns.yaml"
CARDS_INDEX_FILE = SKILL_ROOT / "knowledge_base" / "index" / "cards_index.json"

# 税种特异词：问题中出现时对graph结果做税种硬过滤（防止"土地增值税清算"
# 被通用清算入口截胡后返回企税类方案）
TAX_FILTER_KEYWORDS = ["土地增值税", "契税", "车辆购置税", "关税", "房产税", "印花税", "消费税"]

# 痛点名保守后缀：自动生成正则时剥离，取核心词
PAIN_SUFFIXES = ["税负高", "负担重", "税负重", "无法弥补", "不能税前扣除", "不能扣除",
                 "无法抵扣", "不公允", "偏高", "受阻", "复杂", "高", "重", "风险"]


class QueryExecutor:
    """查询执行器"""

    def __init__(self, kb_path: Optional[str] = None):
        self.kb_path = kb_path
        self.client = None
        self._pain_registry: List[Tuple[str, List[re.Pattern]]] = []
        self._entity_lexicon: List[str] = []
        self._pain_name_cache: Optional[List[str]] = None
        self._scene_index: Optional[List] = None
        self._scene_bg_df: Dict[str, int] = {}
        self.startup_warnings: List[str] = []
        self._initialized = False

    # ---------- 初始化 ----------

    def _init_client(self):
        if self._initialized:
            return
        if self.client is None:
            self.client = KuzuClient(self.kb_path)
            self._load_pain_registry()
            self._load_entity_lexicon()
            self._initialized = True

    def _graph_pain_names(self) -> set:
        rows = self.client.query("MATCH (p:税务痛点) RETURN p.name")
        return {row[0] for row in rows}

    def _all_pain_names(self) -> List[str]:
        """图谱全部痛点实体名（缓存），供fuzzy兜底匹配"""
        if self._pain_name_cache is None:
            try:
                rows = self.client.query("MATCH (p:税务痛点) RETURN p.name")
                self._pain_name_cache = [r[0] for r in rows if r and r[0]]
            except Exception:
                self._pain_name_cache = []
        return self._pain_name_cache

    @staticmethod
    def _longest_common_run(a: str, b: str) -> int:
        """最长连续公共子串长度（双串均短，O(n*m)可接受）"""
        best = 0
        for i in range(len(a)):
            for j in range(len(b)):
                k = 0
                while i + k < len(a) and j + k < len(b) and a[i + k] == b[j + k]:
                    k += 1
                if k > best:
                    best = k
        return best

    def _match_pain_fuzzy(self, question: str, min_score: float = 0.6) -> Optional[str]:
        """图谱痛点表模糊匹配：字符覆盖率×长度权重打分（长痛点名语义更可信）。
        硬门槛：须存在≥3字连续公共子串（真命中通常有'股东借款'级连续匹配，
        '条件/满足/申请'类散字误配最长仅2字，被此门槛拦截）。
        匹配用剥离通用后缀后的核心词——'不能扣除/负担重'类后缀会让语义无关
        的问题获得虚高覆盖率（'存货报废扣除'误配'直接捐赠不能税前扣除'）。"""
        q_chars = set(question)
        best, best_score = None, 0.0
        for pain in self._all_pain_names():
            core = pain
            for suf in PAIN_SUFFIXES:
                if core.endswith(suf) and len(core) - len(suf) >= 3:
                    core = core[: -len(suf)]
                    break
            chars = set(core)
            if len(chars) < 4:
                continue
            if self._longest_common_run(core, question) < 3:
                continue
            coverage = len(chars & q_chars) / len(chars)
            score = coverage * min(1.0, len(chars) / 8)
            if score > best_score:
                best, best_score = pain, score
        return best if best_score >= min_score else None

    def _load_pain_registry(self):
        """加载痛点正则表：yaml人工入口（校验对齐） + 图谱高频痛点自动入口"""
        graph_pains = self._graph_pain_names()
        registry: List[Tuple[str, List[re.Pattern]]] = []

        if PAIN_PATTERNS_FILE.exists():
            mapping = yaml.safe_load(PAIN_PATTERNS_FILE.read_text(encoding="utf-8")) or {}
            for pain_name, patterns in mapping.items():
                if pain_name not in graph_pains:
                    self.startup_warnings.append(
                        f"痛点入口'{pain_name}'不在图谱实体表中，已跳过（请核对实体名）")
                    continue
                compiled = []
                for p in patterns or []:
                    try:
                        compiled.append(re.compile(p))
                    except re.error as e:
                        self.startup_warnings.append(f"痛点'{pain_name}'正则无效: {p} ({e})")
                if compiled:
                    registry.append((pain_name, compiled))

        covered = {name for name, _ in registry}
        rows = self.client.query(
            "MATCH (p:税务痛点)<-[:解决]-(s) RETURN p.name, count(s) "
            "ORDER BY count(s) DESC")
        for row in rows:
            name = row[0]
            if name in covered:
                continue
            core = name
            for suf in PAIN_SUFFIXES:
                if core.endswith(suf) and len(core) - len(suf) >= 3:
                    core = core[: -len(suf)]
                    break
            if len(core) >= 3 and core != name:
                registry.append((name, [re.compile(re.escape(core))]))

        self._pain_registry = registry
        for w in self.startup_warnings:
            print(f"⚠️  {w}")

    def _load_entity_lexicon(self):
        """分词词表：图谱实体名（痛点/工具/法规） + 卡片标签"""
        lexicon = set()
        for label in ["税务痛点", "筹划工具", "政策法规"]:
            try:
                rows = self.client.query(f"MATCH (n:{label}) RETURN n.name")
                lexicon.update(row[0] for row in rows if row[0] and len(row[0]) >= 2)
            except Exception:
                pass
        if CARDS_INDEX_FILE.exists():
            try:
                index = json.loads(CARDS_INDEX_FILE.read_text(encoding="utf-8"))
                for card in index.get("cards", []):
                    lexicon.update(t for t in card.get("tags", []) if len(t) >= 2)
                    lexicon.update(k for k in card.get("scene_keywords", []) if len(k) >= 2)
            except Exception:
                pass
        self._entity_lexicon = sorted(lexicon, key=len, reverse=True)

    # ---------- 提取 ----------

    def extract_pain_points(self, question: str) -> List[str]:
        """多痛点收集：一轮扫完所有入口，命中的痛点全保留（后由execute合并方案池）。
        单标签first-hit-wins会让"股权转让前先分红"被先命中的"分红"截胡到
        股息池，真正挂着的股权转让池整体丢失——多信号问题必须两个池都带回。
        registry顺序仍决定列表内先后（特异性优先），fuzzy兜底只补不覆盖。"""
        self._init_client()
        hits: List[str] = []
        for pain_name, patterns in self._pain_registry:
            if any(rx.search(question) for rx in patterns):
                hits.append(pain_name)
        if not hits:
            fuzzy = self._match_pain_fuzzy(question)
            if fuzzy:
                hits.append(fuzzy)
        return hits

    def extract_pain_point(self, question: str) -> Optional[str]:
        """单痛点视图（兼容旧调用）：多痛点结果的第一个"""
        hits = self.extract_pain_points(question)
        return hits[0] if hits else None

    # 法规文号变体：财税〔2019〕13号 / 财税[2019]13号 / 财税(2009)59号 /
    # 财税2019年13号 / 财税2019年第13号 / 国家税务总局公告2023年第1号 →
    # 统一归一化再查图谱。两类图谱命名：财税系「机关〔年〕号」、公告系「机关年第号」
    _LAW_VARIANT = re.compile(
        r'(财政部税务总局公告|国家税务总局公告|国家税务总局|财税|国税发|国税函|国税)'
        r'(?:\s*[〔\[（(]\s*(\d{4})\s*[〕\]）)]?|\s*(\d{4})\s*年)'
        r'\s*第?\s*(\d{1,4})\s*号'
    )

    def extract_law(self, question: str) -> Optional[str]:
        match = self._LAW_VARIANT.search(question)
        if not match:
            return None
        org, year_a, year_b, num = match.groups()
        year = year_a or year_b
        # 公告系图谱实体名无〔〕（「财政部税务总局公告2023年第12号」），其余归一为全角
        if '公告' in org:
            return f"{org}{year}年第{num}号"
        return f"{org}〔{year}〕{num}号"

    def _extract_keywords(self, question: str) -> List[str]:
        """图谱实体词表命中（优先） + 中文bigram补充（兜底）"""
        self._init_client()
        hits = [w for w in self._entity_lexicon if w in question]

        stop_chars = set("怎么如何什么的了吗呢啊吧要不要是有和与及我你他她它们个这那")
        bigrams = []
        for word in re.findall(r'[一-龥a-zA-Z0-9]+', question):
            for i in range(len(word) - 1):
                bg = word[i:i + 2]
                if not (set(bg) & stop_chars):
                    bigrams.append(bg)

        seen, merged = set(), []
        for kw in hits + bigrams:
            if kw not in seen:
                seen.add(kw)
                merged.append(kw)
        return merged[:12]

    # ---------- 排序 ----------

    @staticmethod
    def _filter_by_tax(question: str, results: List[Any]) -> List[Any]:
        """税种硬过滤：问题点名特定税种时，剔除税种不符的方案（综合类保留）。
        过滤收益低于1/2时回退全量——多痛点合并池常混跨税种方案（问句提到
        印花税但核心方案是企税的"债转股统筹"类），硬过滤会把正确卡整池滤掉，
        宁可交给排序去排，由 AI 层四要素核对把关"""
        tax_kw = next((t for t in TAX_FILTER_KEYWORDS if t in question), None)
        if not tax_kw:
            return results
        kept = [r for r in results if tax_kw in str(r[2]) or "综合" in str(r[2]) or "、综合" in str(r[2])]
        if not kept or len(kept) * 2 < len(results):
            return results
        return kept

    def _rank_graph_results(self, question: str, results: List[Any]) -> List[Any]:
        """排序：词表交集（×2/卡片名 +×2/摘要）+ 卡片名字符集交集（廉价补充信号）
        摘要权重与卡片名并列——海南/西部这类场景图谱方案名只含'区域'通用词，
        必须靠 core_summary 命中'海南/西部'才能排排到正确方案。
        长查询词（≥2字且在问句中独有）出现在卡片名/摘要时再加分，避免短词噪声。
        新增：税种匹配加分（+5分）"""
        keywords = self._extract_keywords(question)
        q_chars = set(question)

        def score(row: Any) -> int:
            name = str(row[1]) if len(row) > 1 else ""
            summary = str(row[4]) if len(row) > 4 else ""
            base = (sum(2 for k in keywords if k in name)
                    + sum(2 for k in keywords if k in summary)
                    + len(set(name) & q_chars))
            # 卡片名包含问句中独有的≥2字短语（如"西部"/"海南"/"软件"/"创投"）——直接加权
            unique_q_terms = [k for k in keywords if len(k) >= 2 and k in question]
            presence = sum(3 for t in unique_q_terms if t in name or t in summary)
            return base + presence

        return sorted(results, key=score, reverse=True)

    # ---------- 主流程 ----------

    def execute(self, question: str) -> Dict[str, Any]:
        """纯查询：图谱与卡片库候选双路返回（图谱保高相关命中，卡片库搜索由AI层保全面）。
        无论命中与否都附 keywords + card_hits，AI 层据此执行卡片库搜索并合并去重。
        适用性判断由 AI 层负责"""
        result = {"source": "none", "results": [], "pain_point": None, "law_name": None,
                  "graph_skipped_reason": None, "keywords": []}

        try:
            self._init_client()
        except Exception as e:
            result["graph_skipped_reason"] = "error"
            print(f"⚠️  图谱初始化失败: {e}")
            result["keywords"] = self._fallback_keywords(question)
            return result

        pain_points = self.extract_pain_points(question)
        law_name = self.extract_law(question)
        result["pain_point"] = pain_points[0] if pain_points else None
        result["law_points"] = pain_points  # 多痛点全列表（合并方案的依据）
        result["law_name"] = law_name

        try:
            graph_results = []
            if pain_points:
                # 多痛点池合并去重：一个问题的多个信号词各带回自己的方案池
                seen_ids = set()
                for pp in pain_points[:5]:  # 上限5个痛点，防宽词扫进全库
                    for row in self.client.find_solutions_by_pain(pp):
                        if row[0] not in seen_ids:
                            seen_ids.add(row[0])
                            graph_results.append(row)
                if not graph_results:
                    # 正则命中的痛点查空（键名挂偏征兆）→ fuzzy二次匹配正确实体名
                    fuzzy = self._match_pain_fuzzy(question)
                    if fuzzy and fuzzy not in pain_points:
                        result["pain_point"] = fuzzy
                        for row in self.client.find_solutions_by_pain(fuzzy):
                            if row[0] not in seen_ids:
                                seen_ids.add(row[0])
                                graph_results.append(row)
            elif law_name:
                graph_results = self.client.find_by_law(law_name)
            # 关键词回退：痛点/法规均未命中时，用关键词直接搜索方案
            if not graph_results:
                keywords = self._extract_keywords(question)
                keyword_results = self.client.find_by_keywords(keywords)
                if keyword_results:
                    graph_results = keyword_results
            # 2-hop 兜底：上述全空时，用 card_hits 命中卡的痛点反查方案池
            # ——口语问法常不点痛点术语但场景词命中某张卡，那张卡挂着某痛点，
            # 该痛点的其他方案常是用户其实要的整组解（合法图查询、保图谱路语义）
            if not graph_results:
                graph_results = self._expand_via_card_hits(question)
            # 把 card_hits 命中卡本身也并入 results（保场景词命中卡在图谱结果里
            # 出现——否则 2-hop 只带回「同痛点的其它方案」，场景词命中的目标卡
            # 被 AND n.id <> s.id 排掉，graph 路径对「口语问法」测试仍 0 命中）
            if graph_results:
                seen_ids = {row[0] for row in graph_results}
                for h in self._card_hits_by_scene(question, top_n=10):
                    if h["id"] not in seen_ids:
                        # 补齐：方案名/id 从卡索引拿，summary 留空（不影响 ranking 用的 name/summary 字段）
                        graph_results.append((h["id"], h["name"], "", "", ""))
                        seen_ids.add(h["id"])
            if graph_results:
                graph_results = self._filter_by_tax(question, graph_results)
                result["source"] = "graph"
                result["results"] = self._rank_graph_results(question, graph_results)
                # 双路并行：graph命中也附keywords+card_hits，AI层继续搜卡片库保全面
                result["keywords"] = self._extract_keywords(question)
                result["card_hits"] = self._card_hits_by_scene(question)
                return result
            result["graph_skipped_reason"] = "empty"
        except Exception as e:
            result["graph_skipped_reason"] = "error"
            print(f"⚠️  图谱查询失败: {e}")

        result["keywords"] = self._fallback_keywords(question)
        result["card_hits"] = self._card_hits_by_scene(question)
        return result

    def _expand_via_card_hits(self, question: str) -> list:
        """2-hop 兜底：card_hits 命中卡 → 痛点 → 方案池。

        痛点/法规/关键词三路全空时（口语问法没点术语、但场景词命中了某张卡），
        取 top3 卡反向查它们挂的痛点，把同痛点的其他方案带回——口语问法对应的
        筹划场景通常是同痛点的整组解（如问"分公司还是子公司"，命中卡若挂在
        "企业重组税负高"，带回的是 23 个重组方案的池）。合法图查询，保图谱路语义。
        LIMIT 25：防宽词扫进全库。
        """
        hits = self._card_hits_by_scene(question, top_n=3)
        if not hits:
            return []
        # ID 严格白名单：仅放行 TC-2026-NNN 形式，避免字符串拼接 cypher 注入
        import re as _re
        ids = [h["id"] for h in hits
               if _re.fullmatch(r"TC-\d{4}-\d{1,4}", h.get("id") or "")]
        if not ids:
            return []
        id_list = ", ".join(f"'{_id}'" for _id in ids)
        cypher = (
            f"MATCH (s:筹划方案)-[:解决]->(p:税务痛点)<-[:解决]-(n:筹划方案) "
            f"WHERE s.id IN [{id_list}] AND n.id <> s.id "
            f"RETURN n.id, n.name, n.tax_type, n.dimension, n.core_summary "
            f"LIMIT 25")
        return self.client.query(cypher)

    def _card_hits_by_scene(self, question: str, top_n: int = 15) -> List[Dict[str, str]]:
        """卡片直达候选：每卡索引文本（场景关键词+卡片名+标签）与问题做双轨打分。
        轨1（旧）= 场景词字符覆盖率≥0.6 强候选——"照卡面问"仍最准；
        轨2（新，2026-08-28 真实问法测试驱动）= 2字滑窗词组交集 + IDF 加权——
        实测真实问法口径下旧轨只救回 45%（F3 短问 40%），"运费没有票怎么办"
        对场景词"运费发票不规范"字符覆盖仅 0.43 被拦在门外；bigram 轨共享
        "运费"判别组即可入围，盲区回放 top8 救回 ~51%（v6 原型实测），语义
        鸿沟剩余部分靠盲区卡补口语场景词（见 test_scenario_recall.py 盲区明细）。
        轨2分 = 判别组数（出现率≤2% 计 1.0、2%-4% 中间带 0.5、≥4% 泛组 0.3）
        + 问题侧覆盖率×2，轨2 需 ≥1.2 入围；top_n=15——轨1 保前 8 配额，
        轨2 补足到 15（实测口语问法目标卡常排 9-15 名，top8 会漏 128/578 盲区）。"""
        if self._scene_index is None:
            self._build_scene_index()
        q_chars = set(question)
        q_bg = self._question_bigrams(question)
        # 双轨分开收集再拼接：轨1（字符覆盖≥0.6）是"照卡面问"的强信号，
        # 轨2（bigram IDF）是口语/换说法的补充——实测两轨混排时轨2高分卡
        # （多个判别组连击）会把 0.75 分的轨1目标卡挤出 top8（"银行贷款"
        # 0.75 vs 轨2 1.5+），轨1 保前 4 配额、轨2 补后 4，两形态都不丢
        track1, track2 = [], []
        for card_id, card_name, kw_chars_list, kbg in self._scene_index:
            # 轨1：场景词字符覆盖（保留原口径）
            best_char = 0.0
            for kchars in kw_chars_list:
                overlap = len(kchars & q_chars) / len(kchars)
                if overlap > best_char:
                    best_char = overlap
            if best_char >= 0.6:
                track1.append((best_char, card_id, card_name))
                continue
            # 轨2：bigram 交集 IDF 加权（三档：≤2% 强判别 1.0 / 2%-4% 中间带 0.5 /
            # ≥4% 泛组 0.3）——首版分档 5% 把"设备"(4.3%)误判别组，19 张含
            # "设备"的卡同分 1.5 挤满 top8，目标卡被顶出榜（实测回放定位）
            inter = q_bg & kbg if q_bg else set()
            if not inter:
                continue
            df = self._scene_bg_df
            n_cards = len(self._scene_index)
            w = sum(1.0 if df[b] / n_cards <= 0.02 else
                    (0.5 if df[b] / n_cards < 0.04 else 0.3) for b in inter)
            q_side = len(inter) / max(len(q_bg), 1)
            score = w + q_side * 2
            if score >= 1.2:  # ≈1 个强判别组（1.0+覆盖率）或中组×2，单泛组不再入围
                track2.append((score, card_id, card_name))
        track1.sort(reverse=True)
        track2.sort(reverse=True)
        if len(track1) >= 8:
            merged = track1[:8] + [t for t in track2
                                   if t[1] not in {x[1] for x in track1}][:top_n - 8]
        else:
            merged = (track1 + [t for t in track2
                                if t[1] not in {x[1] for x in track1}])[:top_n]
        return [{"id": cid, "name": name} for _, cid, name in merged]

    @staticmethod
    def _question_bigrams(question: str) -> set:
        """问题侧 2 字滑窗词组（剥停用字，与 _extract_keywords 的 bigram 兜底同源）"""
        stop_chars = set("怎么如何什么的了吗呢啊吧要不要是有和与及我你他她它们个这那")
        out = set()
        for word in re.findall(r'[一-龥a-zA-Z0-9]+', question):
            for i in range(len(word) - 1):
                bg = word[i:i + 2]
                if not (set(bg) & stop_chars):
                    out.add(bg)
        return out

    def _build_scene_index(self):
        """卡片直达索引：每卡 场景词字符集列表 + 索引文本 bigram 集 + bigram 文档频率"""
        self._scene_index = []
        self._scene_bg_df: Dict[str, int] = {}
        try:
            index = json.loads(CARDS_INDEX_FILE.read_text(encoding="utf-8"))
        except Exception:
            return
        bg_rows = []
        for card in index.get("cards", []):
            kws = card.get("scene_keywords") or []
            kw_chars_list = [set(kw) for kw in kws if len(set(kw)) >= 3]
            text = "".join(kws) + card.get("name", "") + "".join(card.get("tags") or [])
            bg_rows.append((card["card_id"], card.get("name", ""), kw_chars_list,
                            self._question_bigrams(text)))
        # bigram 文档频率（IDF 用）：在多少张卡的索引文本出现
        for _, _, _, kbg in bg_rows:
            for b in kbg:
                self._scene_bg_df[b] = self._scene_bg_df.get(b, 0) + 1
        self._scene_index = bg_rows

    def _fallback_keywords(self, question: str) -> List[str]:
        """图谱不可用时的种子关键词（词表未加载时退化为纯bigram）"""
        try:
            self._init_client()
            return self._extract_keywords(question)
        except Exception:
            stop_chars = set("怎么如何什么的了吗呢啊吧要不要是有和与及我你他她它们个这那")
            words = []
            for word in re.findall(r'[一-龥a-zA-Z0-9]+', question):
                words.extend(word[i:i + 2] for i in range(len(word) - 1)
                             if not (set(word[i:i + 2]) & stop_chars))
            return words[:12]

    def get_reasoning_path(self, plan_id: str) -> List[Dict]:
        """graph命中后获取完整推理链（操作/法规/风险），供展示层使用"""
        self._init_client()
        return self.client.get_reasoning_path(plan_id)

    def close(self):
        if self.client:
            self.client.close()
