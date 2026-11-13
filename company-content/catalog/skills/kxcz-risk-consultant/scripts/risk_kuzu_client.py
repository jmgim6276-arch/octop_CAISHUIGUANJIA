#!/usr/bin/env python3
"""
KuzuDB图数据库查询封装 - 税务风险图谱查询
"""

import os
import sys
from pathlib import Path
try:
    from .kxcz_graph import graph_path
except ImportError:
    from kxcz_graph import graph_path
from typing import Dict, List, Any, Optional

try:
    import kuzu
except ImportError:
    raise ImportError(
        "未安装 kuzu——请先运行 ./install.sh（或 venv 内 pip install -r requirements.txt）"
    )


class RiskKuzuClient:
    """KuzuDB图数据库客户端 - 风险查询"""

    def __init__(self, kb_path: Optional[str] = None):
        if kb_path is None:
            kb_path = os.environ.get(
                "KNOWLEDGE_BASE_PATH",
                str(Path(__file__).parent.parent / "knowledge_base")
            )
        self.kb_path = Path(kb_path)
        self.db_path = graph_path(self.kb_path / "graph_db" / "tax_risk.db")
        self._db = None
        self._conn = None

    @property
    def conn(self):
        if self._conn is None:
            self._connect()
        return self._conn

    def _connect(self):
        if not self.db_path.exists():
            raise FileNotFoundError(
                f"风险图数据库不存在: {self.db_path}——请确认安装完整"
                "（知识库资源缺失，请在财税管家中检查公司内容更新或联系管理员）"
            )
        # 只读打开：允许多进程并发查询；写操作由 tax-risk-injector 离线维护
        self._db = kuzu.Database(str(self.db_path), read_only=True, buffer_pool_size=128 * 1024 * 1024)
        self._conn = kuzu.Connection(self._db)

    def _escape(self, value: str) -> str:
        return str(value).replace("'", "\\'") if value else ""

    def query(self, cypher: str) -> List[Dict]:
        if self._conn is None:
            try:
                self._connect()
            except Exception as e:
                print(f"❌ 风险知识库无法打开（安装问题，非查询问题）: {e}")
                print("   排查: 重跑 install.sh → 检查 KNOWLEDGE_BASE_PATH → 卡包不完整则覆盖安装")
                return []
        try:
            result = self._conn.execute(cypher)
            rows = []
            while result.has_next():
                row = result.get_next()
                rows.append(row)
            return rows
        except Exception as e:
            print(f"❌ 查询失败: {e}")
            return []

    def find_risk_by_signal(self, signal: str, max_depth: int = 3) -> List[Dict]:
        """根据风险触发信号查找完整因果链"""
        cypher = f"""
        MATCH (信号:风险触发信号 {{name: '{self._escape(signal)}'}})
              <-[:触发]-(行为:风险行为)
        RETURN 行为.name, 信号.name
        LIMIT 25
        """
        results = self.query(cypher)
        if not results:
            return []
        enriched = []
        for row in results:
            behavior_name, signal_name = row[0], row[1]
            consequences = []
            for rel_type, node_type in [
                ("导致行政", "风险后果行政"),
                ("导致刑事", "风险后果刑事"),
                ("导致信用", "风险后果信用"),
            ]:
                c = f"""
                MATCH (信号2:风险触发信号 {{name: '{self._escape(signal_name)}'}})
                      -[:{rel_type}]->(后果:{node_type})
                RETURN 后果.name
                LIMIT 5
                """
                for r in self.query(c):
                    consequences.append({"type": rel_type, "name": r[0]})
            # 附上包含该信号的来源卡片（供AI层定位完整卡片与法律依据）
            cards = []
            card_q = f"""
            MATCH (card:风险卡片)-[:包含]->(s:风险触发信号 {{name: '{self._escape(signal_name)}'}})
            RETURN card.id, card.name, card.risk_level, card.risk_category, card.tax_type
            LIMIT 5
            """
            for r in self.query(card_q):
                cards.append({
                    "card_id": r[0], "card_name": r[1], "risk_level": r[2],
                    "risk_category": r[3], "tax_type": r[4],
                })
            enriched.append({
                "behavior": behavior_name, "signal": signal_name,
                "consequences": consequences, "cards": cards,
            })
        return enriched

    def find_causal_chain(self, keyword: str) -> List[Dict]:
        """根据关键词追踪完整因果链"""
        cypher = f"""
        MATCH (行为:风险行为)
              -[:触发]->(信号:风险触发信号)
        WHERE 行为.name CONTAINS '{self._escape(keyword)}'
        RETURN 行为.name, 信号.name
        LIMIT 25
        """
        results = self.query(cypher)
        if not results:
            return []
        enriched = []
        for row in results:
            behavior_name, signal_name = row[0], row[1]
            consequences = []
            for rel_type, node_type in [
                ("导致行政", "风险后果行政"),
                ("导致刑事", "风险后果刑事"),
                ("导致信用", "风险后果信用"),
            ]:
                c = f"""
                MATCH (信号2:风险触发信号 {{name: '{self._escape(signal_name)}'}})
                      -[:{rel_type}]->(后果:{node_type})
                RETURN 后果.name
                LIMIT 5
                """
                for r in self.query(c):
                    consequences.append({"type": rel_type, "name": r[0]})
            enriched.append({"behavior": behavior_name, "signal": signal_name, "consequences": consequences})
        return enriched

    def find_related_risks(self, risk_name: str) -> List[Dict]:
        """关联风险扫描"""
        cypher = f"""
        MATCH (card1:风险卡片)-[:关联风险]->(card2:风险卡片)
        WHERE card1.name CONTAINS '{self._escape(risk_name)}'
        RETURN card2.id, card2.name, card2.risk_level
        LIMIT 10
        """
        return self.query(cypher)

    def get_card_by_id(self, card_id: str) -> Optional[Dict]:
        """根据卡片ID获取风险卡片详情"""
        cypher = f"""
        MATCH (card:风险卡片 {{id: '{self._escape(card_id)}'}})
        RETURN card.id, card.name, card.risk_category, card.tax_type, card.risk_level, card.causal_chain
        """
        results = self.query(cypher)
        if not results:
            return None
        row = results[0]
        return {
            "id": row[0], "name": row[1], "risk_category": row[2],
            "tax_type": row[3], "risk_level": row[4], "causal_chain": row[5]
        }

    def get_card_entities(self, card_id: str) -> Dict[str, List]:
        """获取风险卡片关联的所有实体"""
        entities = {}
        for entity_type in ["风险触发信号", "风险行为", "风险加重因素", "风险后果行政", "风险后果刑事", "风险后果信用"]:
            cypher = f"""
            MATCH (card:风险卡片 {{id: '{self._escape(card_id)}'}})-[:包含]->(n:{entity_type})
            RETURN n.name
            """
            results = self.query(cypher)
            if results:
                entities[entity_type] = [r[0] for r in results]
        return entities

    def find_by_risk_category(self, category: str) -> List[Dict]:
        """根据风险类别查找卡片"""
        cypher = f"""
        MATCH (card:风险卡片 {{risk_category: '{self._escape(category)}'}})
        RETURN card.id, card.name, card.risk_level, card.tax_type
        LIMIT 10
        """
        return self.query(cypher)

    def find_by_risk_level(self, level: str) -> List[Dict]:
        """根据风险等级查找卡片"""
        cypher = f"""
        MATCH (card:风险卡片 {{risk_level: '{self._escape(level)}'}})
        RETURN card.id, card.name, card.risk_category, card.tax_type
        LIMIT 10
        """
        return self.query(cypher)

    def close(self):
        if self._db:
            self._db.close()
            self._db = None
            self._conn = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
