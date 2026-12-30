"""Standalone offline HTML. The discussion copy only admits validated quote/edit pairs."""

from __future__ import annotations

from html import escape
from typing import Any


def html_report(record: dict[str, Any], *, internal: bool) -> bytes:
    findings = record["findings"]
    accepted = [f for f in findings if f["status"] == "accepted"]
    written = [f for f in accepted if not f["issue"]]
    rows = findings if internal else written
    title = "合同审查报告" if internal else "合同修改沟通稿"
    out = [
        f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none';form-action 'none'">
    <title>{title}</title><style>
    *{{box-sizing:border-box}}body{{max-width:820px;margin:0 auto;padding:38px 24px 65px;
    font:15px/1.75 'Microsoft YaHei',sans-serif;background:white;color:#242c37;overflow-wrap:anywhere}}
    h1{{font-size:25px;letter-spacing:.02em;margin:0 0 6px}}h2{{font-size:17px;margin:0 0 10px}}
    small,header p{{color:#51657d}}p{{margin:6px 0;white-space:pre-wrap}}
    header{{border-bottom:2px solid #4c6c93;padding-bottom:18px}}
    section{{padding:18px 0;border-bottom:1px solid #dfe5ed;break-inside:avoid}}
    blockquote{{padding:5px 12px;margin:8px 0;background:#f5f7fa;white-space:pre-wrap}}
    .edit{{color:#24633d}}.warning{{color:#954639}}footer{{margin-top:20px}}
    @page{{margin:18mm}}@media print{{body{{padding:0;font-size:11pt}}}}
    </style></head><body><header><h1>{title}</h1>"""
    ]
    if internal:
        pending = sum(f["status"] == "pending" for f in findings)
        ignored = sum(f["status"] == "ignored" for f in findings)
        mode = {"general": "合同综合", "tax": "合同涉税", "all": "联合审查"}[record["mode"]]
        out.append(f"""<p>{escape(record["filename"])} · {mode} · 我方立场 {escape(record["stance"])}</p>
        <small>内部复核使用 · 第 {record.get("revision", 1)} 次保存 · {escape(record.get("updated_at") or record["created_at"])}</small>
        <p>本地预扫，未调用 AI，未联网核验法律依据或主体信息。范围仅含可读取的正文和表格。</p>
        <p>共 {len(rows)} 项　待处理 {pending}　已忽略 {ignored}　已采纳 {len(accepted)}
        （可写入 {len(written)}，需人工处理 {len(accepted) - len(written)}）</p>""")
    else:
        out.append(f"<p>以下 {len(rows)} 处修改供双方核对，具体文字以双方最终确认的合同为准。</p>")
    out.append("</header>")
    if not rows:
        out.append("<p>未发现匹配的线索，仍需人工核对。</p>")
    for i, f in enumerate(rows, 1):
        suffix = ""
        if internal:
            decision = {"pending": "待处理", "ignored": "已忽略", "accepted": "已采纳"}[f["status"]]
            source = {"general": "合同综合", "tax": "合同涉税", "manual": "手工修订"}.get(
                f["source"], "本地规则"
            )
            suffix = f" · {escape(f['title'])} <small>{escape(f['level'])} · {source} · {decision}</small>"
        out.append(f"""<section><h2>{i}. 第 {f["paragraph"] + 1} 段{suffix}</h2>
            <blockquote>原文　{escape(f["quote"])}</blockquote>""")
        if internal:
            out.append(f"<p>{escape(f['reason'])}</p>")
        replacement = f["replacement"] if f["status"] == "accepted" else f["suggestion"]
        if replacement:
            out.append(f'<p class="edit">建议改为　{escape(replacement)}</p>')
        if internal and f["issue"]:
            out.append(
                f'<p class="warning">未写入 Word 修订版，请人工核对原文位置和格式（{escape(f["issue"])}）。</p>'
            )
        out.append("</section>")
    out.append("</body></html>")
    return "".join(out).encode("utf-8")
