@echo off
echo 🚀 税务风险自查咨询Skill - 安装

rem 切到脚本所在目录（允许从任意 CWD 调用）
cd /d "%~dp0"

python --version >nul 2>&1
if errorlevel 1 (
    echo ❌ 未找到Python，请先安装Python 3.10+
    exit /b 1
)

echo 📦 创建虚拟环境...
python -m venv venv

echo 📦 安装依赖...
call venv\Scripts\activate
pip install --upgrade pip
pip install -r requirements.txt

echo 📁 创建知识库目录...
mkdir knowledge_base\risk_cards 2>nul
mkdir knowledge_base\graph_db 2>nul
mkdir knowledge_base\risk_index 2>nul

echo 🔍 验证安装...
python scripts\verify_install.py

echo.
echo ✅ 安装完成！
echo 📖 使用说明：
echo   1. 激活环境: venv\Scripts\activate
echo   2. 描述您的业务操作，获取风险扫描报告
