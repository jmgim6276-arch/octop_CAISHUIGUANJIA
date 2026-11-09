#!/usr/bin/env python3
"""安装验证脚本"""

import sys
from pathlib import Path
from kxcz_graph import graph_path


def main():
    print("🔍 验证税务筹划咨询Skill安装...\n")

    print("📦 检查Python依赖...")
    try:
        import kuzu
        print("   ✅ kuzu 已安装")
    except ImportError:
        print("   ❌ kuzu 未安装，请运行: pip install kuzu")
        return 1
    try:
        import yaml
        print("   ✅ pyyaml 已安装")
    except ImportError:
        print("   ⚠️  pyyaml 未安装（可选）")

    print("\n📁 检查知识库...")
    kb_path = Path(__file__).parent.parent / "knowledge_base"
    if not kb_path.exists():
        print("   ❌ 知识库目录不存在")
        return 1

    cards_dir = kb_path / "cards"
    if cards_dir.exists():
        cards = list(cards_dir.glob("TC-*.md"))
        print(f"   ✅ TC卡片: {len(cards)} 张")

    graph_db = graph_path(kb_path / "graph_db" / "tax_knowledge.db")
    if graph_db.exists():
        print(f"   ✅ 图数据库存在")
    else:
        print("   ❌ 图数据库不存在")
        return 1

    print("\n🗄️  验证图数据库...")
    try:
        import kuzu
        db = kuzu.Database(str(graph_db), read_only=True, buffer_pool_size=128 * 1024 * 1024)
        conn = kuzu.Connection(db)
        result = conn.execute("CALL show_tables() RETURN *")
        tables = []
        while result.has_next():
            tables.append(result.get_next()[0])
        print(f"   ✅ 数据库连接成功，包含 {len(tables)} 张表")
        conn.close()
        db.close()
    except Exception as e:
        print(f"   ❌ 数据库连接失败: {e}")
        return 1

    print("\n✅ 安装验证通过！")
    print("📖 按 SKILL.md 指引使用本Skill")
    return 0


if __name__ == "__main__":
    sys.exit(main())
