#!/usr/bin/env python3
"""
RC风险卡片库搜索封装（双路并行中的卡片库路，保证全面召回）
"""

import os
import re
from pathlib import Path
from typing import List, Dict, Optional
from dataclasses import dataclass


@dataclass
class RiskCardMatch:
    file_path: str
    card_id: str
    name: str
    risk_level: str
    risk_category: str
    score: int
    matched_fields: List[str]
    content: str


class RiskCardSearcher:
    """RC风险卡片搜索器"""

    def __init__(self, cards_dir: Optional[str] = None):
        if cards_dir is None:
            cards_dir = os.environ.get(
                "CARDS_DIR",
                str(Path(__file__).parent.parent / "knowledge_base" / "risk_cards")
            )
        self.cards_dir = Path(cards_dir)

    def search(self, keywords: List[str], max_results: int = 5) -> List[RiskCardMatch]:
        if not self.cards_dir.exists():
            return []

        results = []
        for md_file in self.cards_dir.glob("*.md"):
            score, matched_fields, content = self._score_file(md_file, keywords)
            if score > 0:
                card_id, name, risk_level, risk_category = self._extract_metadata(content)
                results.append(RiskCardMatch(
                    file_path=str(md_file),
                    card_id=card_id or md_file.stem,
                    name=name or md_file.stem,
                    risk_level=risk_level or "🟢低危",
                    risk_category=risk_category or "未分类",
                    score=score,
                    matched_fields=matched_fields,
                    content=content
                ))

        results.sort(key=lambda x: x.score, reverse=True)
        return results[:max_results]

    def _score_file(self, file_path: Path, keywords: List[str]) -> tuple:
        content = file_path.read_text(encoding='utf-8')
        metadata = self._extract_metadata_section(content)

        score = 0
        matched_fields = []

        scene_keywords = self._extract_field(metadata, "场景关键词")
        for kw in keywords:
            if kw in scene_keywords:
                score += 10
                matched_fields.append("场景关键词")

        tags = [t.lstrip('#') for t in self._extract_field(metadata, "关键标签").split() if t]
        for kw in keywords:
            if any(kw in tag or tag in kw for tag in tags):
                score += 7
                matched_fields.append("关键标签")

        name = self._extract_field(metadata, "卡片名称")
        if name:
            for kw in keywords:
                if kw in name or name in kw:
                    score += 5
                    matched_fields.append("卡片名称")

        signals = self._extract_field(metadata, "风险触发信号")
        for kw in keywords:
            if kw in signals:
                score += 8
                matched_fields.append("风险触发信号")

        behaviors = self._extract_field(metadata, "风险行为")
        for kw in keywords:
            if kw in behaviors:
                score += 8
                matched_fields.append("风险行为")

        for kw in keywords:
            if kw in content:
                score += 1
                matched_fields.append("全文")

        return score, list(set(matched_fields)), content

    def _extract_metadata_section(self, content: str) -> str:
        match = re.search(r'## 元数据区\n(.*?)(?=\n## |$)', content, re.DOTALL)
        return match.group(1) if match else ""

    def _extract_field(self, metadata: str, field_name: str) -> str:
        pattern = rf'\*\*{field_name}\*\*[：:]\s*(.+?)(?=\n- \*\*|\n\*\*|\n\n|\n## |$)'
        match = re.search(pattern, metadata, re.DOTALL)
        return match.group(1).strip() if match else ""

    def _extract_metadata(self, content: str) -> tuple:
        metadata = self._extract_metadata_section(content)
        card_id = self._extract_field(metadata, "卡片ID")
        name = self._extract_field(metadata, "卡片名称")
        risk_level = self._extract_field(metadata, "风险等级")
        risk_category = self._extract_field(metadata, "风险类别")
        return card_id, name, risk_level, risk_category

    def get_card_by_id(self, card_id: str) -> Optional[str]:
        match = re.fullmatch(r"RC-(\d{4})-(\d{1,6})", card_id)
        if not match:
            return None
        file_path = self.cards_dir / f"{card_id}.md"
        if not file_path.exists():
            file_path = self.cards_dir / f"RC-{match[1]}-{int(match[2]):03d}.md"
        if file_path.exists():
            return file_path.read_text(encoding='utf-8')
        return None
