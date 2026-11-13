# 税务风险自查咨询Skill

基于KuzuDB风险知识图谱的税务风险自查工具。

> **知识库快照**：v2026.10.31 · 法规收录截至 2026-07-31 · 全库效力复核 2026.09.21
> 本知识库持续进化——新版知识库包发布后，解压整个覆盖 `.claude/Skills/税务风险自查/` 同名目录即可（卡库+索引+图谱同步更新）。知识库由维护方统一更新与复核，请勿自行增删改 `knowledge_base/` 内文件。

## 版权与使用范围



## 快速安装

### Linux/macOS

```bash
./install.sh
source venv/bin/activate
```

### Windows

```cmd
install.bat
venv\Scripts\activate
```

安装完成后可运行装机验证：`python scripts/verify_install.py`（检查依赖、卡库完整性并真实连一次图数据库）。

## 使用

向本Skill描述您的业务操作，即可获得风险扫描报告。四种问法都支持：

- **单点深挖**：描述具体业务或异常（如"预收账款挂账两年没确认收入"）→ 输出因果链（触发信号→加重因素→后果分级）+ 法律依据 + 自查步骤
- **全景扫描**：宽泛排查（如"帮我做个税务体检""公司有哪些税务风险"）→ 先输出分类别核查清单，勾选暴露面后逐项深挖
- **数据分析**：提供报表/申报表/发票明细等数据文件 → 先勾稽比对产出风险信号，再回查卡片库，每项风险锚定您数据里的具体数字
- **报告生成**：要求正式文书（如"按模板生成一份税务自查报告"）→ 按行业/税种选 Word 模板（通用/增值税/企业所得税/个税/房地产/建筑/医药/电商/制造共 10 套），将自查发现填充为 docx 报告文件，版式与模板一致；报告为草稿，定稿需企业复核确认

## 环境要求

- Python 3.10+

若系统自带 python3 版本低于 3.10（安装脚本会自动拦截并提示），任选其一安装新版：

```bash
# 方式一：Homebrew（macOS/Linux）
brew install python@3.12

# 方式二：uv（跨平台，无需管理员权限）
curl -LsSf https://astral.sh/uv/install.sh | sh
uv python install 3.12   # 之后用 uv venv venv --python 3.12 替代 install.sh 中的创建步骤
```

## 版本记录

- v2.3.0 (2026-10-28)：新增报告生成模式——10 套 docx 自查报告模板（2 通用 + 3 税种 + 5 行业，`references/report_templates/`），`scripts/report_filler.py` 在模板原件上填充保留版式。依赖新增 python-docx，升级后请重跑 `install.sh` 或 `pip install -r requirements.txt`。
- v2.2.4 及以前：见 git 历史。
