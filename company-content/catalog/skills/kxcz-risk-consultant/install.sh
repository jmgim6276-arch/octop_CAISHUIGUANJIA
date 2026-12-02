#!/bin/bash
set -e

echo "🚀 税务风险自查咨询Skill - 安装"

# 切到脚本所在目录（允许从任意 CWD 调用）
cd "$(dirname "$0")"

PYTHON_VERSION=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
REQUIRED_VERSION="3.10"

if [ "$(printf '%s\n' "$REQUIRED_VERSION" "$PYTHON_VERSION" | sort -V | head -n1)" != "$REQUIRED_VERSION" ]; then
    echo "❌ 需要 Python 3.10+，当前版本: $PYTHON_VERSION"
    exit 1
fi
echo "✅ Python版本: $PYTHON_VERSION"

echo "📦 创建虚拟环境..."
python3 -m venv venv

echo "📦 安装依赖..."
source venv/bin/activate
pip install --upgrade pip > /dev/null 2>&1
pip install -r requirements.txt

echo "📁 创建知识库目录..."
mkdir -p knowledge_base/risk_cards
mkdir -p knowledge_base/graph_db
mkdir -p knowledge_base/risk_index

echo "🔍 验证安装..."
python scripts/verify_install.py

echo ""
echo "✅ 安装完成！"
echo "📖 使用说明："
echo "  1. 激活环境: source venv/bin/activate"
echo "  2. 描述您的业务操作，获取风险扫描报告"
