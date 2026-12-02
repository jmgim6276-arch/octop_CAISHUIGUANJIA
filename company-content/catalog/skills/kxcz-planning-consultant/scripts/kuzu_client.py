#!/usr/bin/env python3
"""
KuzuDB图数据库查询封装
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
    raise ImportError("需要管理员安装本机 company-skills 依赖；运行时不自动安装软件。")


class KuzuClient:
    """KuzuDB图数据库客户端"""

    def __init__(self, kb_path: Optional[str] = None):
        if kb_path is None:
            kb_path = os.environ.get(
                "KNOWLEDGE_BASE_PATH",
                str(Path(__file__).parent.parent / "knowledge_base")
            )
        self.kb_path = Path(kb_path)
        self.db_path = graph_path(self.kb_path / "graph_db" / "tax_knowledge.db")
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
                f"图数据库不存在: {self.db_path}——请确认安装完整"
                "（知识库资源缺失，请在财税管家中检查公司内容更新或联系管理员）"
            )
        # 只读打开：允许多进程并发查询；写操作由 tax-planning-injector 离线维护
        self._db = kuzu.Database(str(self.db_path), read_only=True, buffer_pool_size=128 * 1024 * 1024)
        self._conn = kuzu.Connection(self._db)

    def query(self, cypher: str) -> List[Dict]:
        if self._conn is None:
            try:
                self._connect()
            except Exception as e:
                print(f"❌ 筹划知识库无法打开（安装问题，非查询问题）: {e}")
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

    def find_solutions_by_pain(self, pain_point: str, max_depth: int = 3) -> List[Dict]:
        # LIMIT 25：重组类痛点挂 23 方案，LIMIT 10 会整批丢弃细化场景卡
        cypher = f"""
        MATCH (pain:税务痛点 {{name: '{pain_point}'}})
              <-[:解决]-(plan:筹划方案)
        RETURN plan.id, plan.name, plan.tax_type, plan.dimension, plan.core_summary
        LIMIT 25
        """
        return self.query(cypher)

    def find_by_law(self, law_name: str) -> List[Dict]:
        # LIMIT 25：59号文挂 55 方案，LIMIT 10 会截断法规反查全景
        cypher = f"""
        MATCH (law:政策法规 {{name: '{law_name}'}})
              <-[:依据]-(plan:筹划方案)
        RETURN plan.id, plan.name, plan.tax_type, plan.dimension
        LIMIT 25
        """
        return self.query(cypher)

    def get_reasoning_path(self, plan_id: str) -> List[Dict]:
        cypher = f"""
        MATCH (plan:筹划方案 {{id: '{plan_id}'}})-[r]->(target)
        RETURN plan.name, label(r), target.name
        """
        return self.query(cypher)

    def find_by_keywords(self, keywords: List[str], limit: int = 15) -> List[Dict]:
        """关键词图谱搜索：当痛点匹配失败时，用关键词直接搜索方案"""
        if not keywords:
            return []
        # 构建OR条件：方案名或摘要包含任一关键词
        conditions = []
        for kw in keywords[:6]:  # 上限6个关键词，避免查询过长
            safe_kw = kw.replace("'", "\\'")
            conditions.append(
                f"(plan.name CONTAINS '{safe_kw}' OR "
                f"plan.core_summary CONTAINS '{safe_kw}')"
            )
        where_clause = " OR ".join(conditions)
        cypher = f"""
        MATCH (plan:筹划方案)
        WHERE {where_clause}
        RETURN plan.id, plan.name, plan.tax_type, plan.dimension, plan.core_summary
        LIMIT {limit}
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
