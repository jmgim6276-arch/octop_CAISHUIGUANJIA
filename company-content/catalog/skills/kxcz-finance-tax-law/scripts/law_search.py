#!/usr/bin/env python3
"""
法律条文检索工具 - 财税法技能配套脚本

在 references/ 目录下的法律条文参考文档中进行关键词检索，
快速定位相关法律条款。

用法:
    python law_search.py --keyword "经济补偿" [--law labor|social-insurance|tax|all]
    python law_search.py --law labor --list-all
    python law_search.py --keyword "第三十六条" --law labor

示例:
    python law_search.py --keyword "社保缴费基数"
    python law_search.py --keyword "经济补偿金" --law labor
    python law_search.py --keyword "个税专项附加扣除" --law tax
    python law_search.py --law social-insurance --list-all
"""

import argparse
import os
import re
import sys
from pathlib import Path
from typing import List, Dict, Tuple

# Windows UTF-8 输出处理
if sys.platform == 'win32':
    try:
        if hasattr(sys.stdout, 'reconfigure'):
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        if hasattr(sys.stderr, 'reconfigure'):
            sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

# 法律文档映射
LAW_FILES = {
    "labor": {
        "file": "labor-law-quick-reference.md",
        "name": "劳动法与劳动合同法",
        "laws": ["劳动法", "劳动合同法", "劳动争议调解仲裁法"],
    },
    "social-insurance": {
        "file": "social-insurance-law-reference.md",
        "name": "社会保险法",
        "laws": ["社会保险法", "住房公积金管理条例", "工伤保险条例"],
    },
    "tax": {
        "file": "tax-laws-reference.md",
        "name": "财税相关法律法规",
        "laws": ["个人所得税法", "企业所得税法", "税收征收管理法", "增值税法", "增值税法实施条例", "增值税暂行条例（历史）"],
    },
}

# 参考文档目录（相对于脚本所在目录的上一级的 references/ 目录）
REFERENCES_DIR = Path(__file__).parent.parent / "references"

# 常用简称 → 全称映射（搜索时自动扩展）
ABBREVIATIONS = {
    "社保": "社会保险",
    "个税": "个人所得税",
    "企税": "企业所得税",
    "公积金": "住房公积金",
    "劳合法": "劳动合同法",
    "税征管法": "税收征收管理法",
    "增值税条例": "增值税暂行条例",
    "工伤保险条例": "工伤保险条例",
}


def load_law_file(law_type: str) -> str:
    """加载指定法律类型的参考文档内容"""
    if law_type not in LAW_FILES:
        return ""
    file_path = REFERENCES_DIR / LAW_FILES[law_type]["file"]
    if not file_path.exists():
        return ""
    return file_path.read_text(encoding="utf-8")


def extract_articles(content: str) -> List[Dict]:
    """
    从文档内容中提取法律条文。

    返回格式: [{"law_name": "...", "article": "第X条", "text": "...", "context": "..."}]
    """
    articles = []
    lines = content.split("\n")

    current_law = ""
    current_section = ""
    i = 0

    while i < len(lines):
        line = lines[i].strip()

        # 识别法律名称标题 (## 一、《xxx》)
        law_match = re.match(r"^##\s+[一二三四五六七八九十]+、[《〈](.+?)[》〉]", line)
        if law_match:
            current_law = law_match.group(1)
            current_section = ""
            i += 1
            continue

        # Every new law-level heading resets attribution, including unclassified headings.
        if re.match(r"^##\s+", line):
            current_law = ""
            current_section = ""
            i += 1
            continue

        # 识别章节标题 (### 第X章 xxx)
        section_match = re.match(r"^###\s+第.+章\s+(.+)", line)
        if section_match:
            current_section = section_match.group(1)
            i += 1
            continue

        # 识别条文标题 (**第X条** 或 **第X条第X款**)
        article_match = re.match(r"^\*\*第([一二三四五六七八九十百零\d]+条(?:第[一二三四五六七八九十\d]+款)?)\*\*\s*(.*)", line)
        if article_match:
            article_num = f"第{article_match.group(1)}"
            article_text = article_match.group(2)

            # 收集条文的后续行（续行内容）
            j = i + 1
            full_text_lines = [article_text] if article_text else []
            while j < len(lines):
                next_line = lines[j].strip()
                # 如果遇到下一个条文、新章节、新法律标题，停止
                if re.match(r"^\*\*第.+条", next_line):
                    break
                if re.match(r"^###\s+", next_line):
                    break
                if re.match(r"^##\s+", next_line):
                    break
                if re.match(r"^---$", next_line):
                    break
                if next_line == "":
                    if full_text_lines:
                        break
                    j += 1
                    continue
                full_text_lines.append(next_line)
                j += 1

            full_text = " ".join(full_text_lines).strip()
            articles.append({
                "law_name": current_law,
                "section": current_section,
                "article": article_num,
                "text": full_text,
            })
            i = j
            continue

        i += 1

    return articles


def expand_keyword(keyword: str) -> List[str]:
    """扩展关键词，将简称转换为全称进行搜索"""
    keywords = [keyword]
    for abbrev, full in ABBREVIATIONS.items():
        if abbrev in keyword:
            expanded = keyword.replace(abbrev, full)
            if expanded not in keywords:
                keywords.append(expanded)
    return keywords


def search_by_keyword(articles: List[Dict], keyword: str) -> List[Dict]:
    """按关键词搜索条文（支持简称自动扩展）"""
    results = []
    search_keywords = expand_keyword(keyword)
    search_keywords_lower = [k.lower() for k in search_keywords]

    for article in articles:
        searchable_text = f"{article['article']} {article['text']} {article['law_name']} {article.get('section', '')}"
        searchable_lower = searchable_text.lower()
        for sk in search_keywords_lower:
            if sk in searchable_lower:
                results.append(article)
                break

    return results


def search_by_article_number(articles: List[Dict], article_keyword: str) -> List[Dict]:
    """按条款编号搜索（如"第三十六条"）"""
    results = []
    # 提取搜索的条编号
    num_match = re.search(r"第([一二三四五六七八九十百零\d]+条)", article_keyword)
    if not num_match:
        return search_by_keyword(articles, article_keyword)

    search_num = num_match.group(1)
    for article in articles:
        if search_num in article["article"]:
            results.append(article)

    return results


def format_result(article: Dict, index: int) -> str:
    """格式化输出单条结果"""
    lines = [
        f"{'='*60}",
        f"【{index}】{article['law_name']} - {article['article']}",
    ]
    if article.get("section"):
        lines.append(f"  章节：{article['section']}")
    lines.append(f"  条文：{article['text']}")
    lines.append(f"{'='*60}")
    return "\n".join(lines)


def list_all_articles(law_type: str) -> None:
    """列出指定法律类型的所有条文"""
    content = load_law_file(law_type)
    if not content:
        print(f"错误：无法加载法律类型 '{law_type}' 的参考文档")
        return

    articles = extract_articles(content)
    law_info = LAW_FILES.get(law_type, {})

    print(f"\n{'='*60}")
    print(f"  {law_info.get('name', law_type)} - 全部条文列表")
    print(f"  共 {len(articles)} 条")
    print(f"{'='*60}\n")

    current_law = ""
    for article in articles:
        if article["law_name"] != current_law:
            current_law = article["law_name"]
            print(f"\n--- 《{current_law}》 ---\n")

        print(format_result(article, articles.index(article) + 1))
        print()


def search(keyword: str, law_type: str = "all") -> None:
    """执行搜索"""
    print(f"\n搜索关键词: '{keyword}'")
    print(f"搜索范围: {law_type}\n")

    all_results = []

    if law_type == "all":
        law_types = list(LAW_FILES.keys())
    else:
        law_types = [law_type]

    for lt in law_types:
        content = load_law_file(lt)
        if not content:
            continue

        articles = extract_articles(content)

        # 判断是否按条款编号搜索
        if re.search(r"第[一二三四五六七八九十百零\d]+条", keyword):
            results = search_by_article_number(articles, keyword)
        else:
            results = search_by_keyword(articles, keyword)

        all_results.extend(results)

    if not all_results:
        print("未找到匹配的法律条文。")
        print("\n建议：")
        print("  1. 尝试使用更短或更通用的关键词")
        print("  2. 检查关键词是否正确")
        print("  3. 使用 --law all 搜索所有法律类型")
        return

    print(f"找到 {len(all_results)} 条匹配结果：\n")

    for i, article in enumerate(all_results, 1):
        print(format_result(article, i))
        print()


def main():
    parser = argparse.ArgumentParser(
        description="法律条文检索工具 - 财税法技能",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python law_search.py --keyword "经济补偿" --law labor
  python law_search.py --keyword "社保缴费" --law social-insurance
  python law_search.py --keyword "个税" --law tax
  python law_search.py --keyword "第三十六条" --law labor
  python law_search.py --law labor --list-all
  python law_search.py --keyword "全部" --law all
        """,
    )

    parser.add_argument(
        "--keyword", "-k",
        help="搜索关键词（如：经济补偿、社保缴费基数、第三十六条）",
    )
    parser.add_argument(
        "--law", "-l",
        choices=["labor", "social-insurance", "tax", "all"],
        default="all",
        help="法律类型：labor(劳动法) | social-insurance(社保法) | tax(税法) | all(全部)",
    )
    parser.add_argument(
        "--list-all",
        action="store_true",
        help="列出指定法律类型的所有条文",
    )

    args = parser.parse_args()

    if args.list_all:
        list_all_articles(args.law)
    elif args.keyword:
        search(args.keyword, args.law)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
