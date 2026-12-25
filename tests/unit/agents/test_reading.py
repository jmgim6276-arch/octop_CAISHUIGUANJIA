"""HTML is another view of one verified deliverable, never a second user file."""

from pathlib import Path

from octop.infra.agents.threads.deliverables import TurnDeliverables


def test_reading_is_ready_on_capture_and_stays_with_that_version(tmp_path: Path):
    workspace = tmp_path / "ws"
    original = workspace / "outputs/客户回款.csv"
    original.parent.mkdir(parents=True)
    original.write_text("客户,金额（元）\n甲公司,2300\n", encoding="utf-8")
    store = TurnDeliverables(tmp_path, "abc")
    one = store.capture(workspace, "outputs/客户回款.csv", "a", created=True)
    assert one
    pages = list(store.directory.rglob("*.html"))
    assert len(pages) == 1
    assert len(str(pages[0])) <= len(str(store.get(one["id"])[1]))
    assert "甲公司" in pages[0].read_text("utf-8")
    assert len(list(original.parent.iterdir())) == 1 and len(store.versions()) == 1
    original.write_text("客户,金额（元）\n乙公司,1900\n", encoding="utf-8")
    two = store.capture(workspace, "outputs/客户回款.csv", "b", created=False)
    assert two
    name, raw = store.reading(one["id"])
    assert name == "客户回款-阅读版.html"
    assert "<table" in raw.decode() and "甲公司" in raw.decode() and "乙公司" not in raw.decode()
    assert "乙公司" in store.reading(two["id"])[1].decode()
    assert TurnDeliverables(tmp_path, "xyz").reading(one["id"]) is None
    assert store.reading("../anything") is None


def test_wide_csv_keeps_column_labels_with_mobile_values(tmp_path):
    from octop.infra.agents.threads.reading import render_reading

    source = tmp_path / "blob"
    source.write_text("客户,金额,份数,负责人\n示例,1000,2,顾问\n", encoding="utf-8")
    html = render_reading("明细.csv", source).decode()
    assert 'data-field="金额"' in html and 'data-field="负责人"' in html
    assert "attr(data-field)" in html


def test_cache_cannot_hide_an_altered_original(tmp_path):
    original = tmp_path / "outputs/金额.txt"
    original.parent.mkdir()
    original.write_text("合计100元", encoding="utf-8")
    store = TurnDeliverables(tmp_path, "test")
    entry = store.capture(tmp_path, "outputs/金额.txt", "amount", created=True)
    store.get(entry["id"])[1].write_text("合计10元", encoding="utf-8")
    assert store.reading(entry["id"]) is None


def test_untrusted_markdown_and_old_receipts(tmp_path):
    import json

    file = tmp_path / "outputs/正文.md"
    file.parent.mkdir()
    file.write_text(
        "# 结论\n\n**先核对**\n\n|项目|金额|\n|---|---|\n|结转|18|\n\n<script>alert(1)</script>\n![来源](https://example.org/p)\n[其他](https://example.org)",
        encoding="utf-8",
    )
    store = TurnDeliverables(tmp_path, "chat")
    entry = store.capture(tmp_path, "outputs/正文.md", "write", created=True)
    data = store.reading(entry["id"])[1]
    html = data.decode()
    assert "<strong>先核对</strong>" in html and "<table" in html
    assert "<script" not in html and "<img" not in html and "href=" not in html
    assert "&lt;script&gt;" in html and "default-src 'none'" in html
    page = next(store.directory.rglob("*.html"))
    page.write_text("<script>bad()</script>", encoding="utf-8")
    assert store.reading(entry["id"])[1] == data
    manifest = next(store.directory.rglob("*.json"))
    old = json.loads(manifest.read_bytes())
    old.pop("reading_digest")
    manifest.write_text(json.dumps(old))
    assert store.reading(entry["id"])[1] == data


def test_reading_text_and_binary_limits(tmp_path):
    import io

    from PIL import Image

    from octop.infra.agents.threads.reading import render_reading

    blob = tmp_path / "object"
    image = io.BytesIO()
    Image.new("RGB", (8, 6), "white").save(image, "PNG")
    blob.write_bytes(image.getvalue())
    assert b"data:image/" in render_reading("图.png", blob)
    blob.write_text('{"编号":"0001","备注":"<script>"}', encoding="utf-8")
    page = render_reading("结果.json", blob).decode()
    assert "0001" in page and "<script>" not in page and "<pre" in page
    blob.write_bytes(b"x" * (9 * 1024 * 1024))
    assert "原件" in render_reading("大表.csv", blob).decode()
    blob.write_bytes(b"not a workbook")
    assert "原件" in render_reading("资料.xlsx", blob).decode()


def test_office_reading_is_escaped_and_printable(tmp_path):
    from openpyxl import Workbook

    from octop.infra.agents.threads.reading import render_reading

    book = Workbook()
    sheet = book.active
    sheet.title = "当月"
    sheet.append(["客户", "金额"])
    sheet.append(["<iframe>", 1600])
    book.create_sheet("内部").sheet_state = "hidden"
    book.save(tmp_path / "blob")
    text = render_reading("回款.xlsx", tmp_path / "blob").decode()
    assert "当月" in text and "内部" not in text and "1600" in text and "<table" in text
    assert "&lt;iframe&gt;" in text and "<iframe>" not in text and "@media print" in text


def test_review_only_and_model_html_never_become_downloadable(tmp_path):
    f = tmp_path / "outputs/试算.html"
    f.parent.mkdir()
    f.write_text("<p>测试</p>", encoding="utf-8")
    store = TurnDeliverables(tmp_path, "private")
    assert store.capture(tmp_path, "outputs/试算.html", "untrusted", created=True) is None
    f.with_suffix(".txt").write_text("待审核", encoding="utf-8")
    assert (
        store.capture(tmp_path, "outputs/试算.txt", "review", created=True, review_only=True)
        is None
    )
    assert not store.versions() and not list(store.directory.rglob("*.html"))
