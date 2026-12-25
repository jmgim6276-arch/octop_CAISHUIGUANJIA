"""Expose the nine bundled 1220 contracts in the embedded download workspace."""

# Keep the ordinary listing and scenario routing intact. Match each catalog
# path to its own compiled fingerprint, even if another supported DOCX is
# substituted under that name. Never enumerate the hidden folder on disk.
_HELPERS = r"""#include <QCryptographicHash>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QSet>

namespace {
QMap<QString, QByteArray> EmbeddedTemplateHashes()
{
    QFile contracts(":/contracts/business.json"), definitions(":/contracts/templates.json");
    if (!contracts.open(QIODevice::ReadOnly) || !definitions.open(QIODevice::ReadOnly)) return {};
    const auto business = QJsonDocument::fromJson(contracts.readAll()).object();
    const auto rows = QJsonDocument::fromJson(definitions.readAll()).array();
    const QSet<QString> allowed = {"ldht", "lwht", "jjht", "jkht", "xsht",
                                   "kpjdht", "zcht", "zfht", "singlesj"};
    QMap<QString, QByteArray> hashes;
    for (const auto& value : rows) {
        const auto row = value.toObject();
        const QString id = row.value("id").toString();
        if (!allowed.contains(id) || row.value("fields").toArray().isEmpty()) continue;
        const QString name = business.value(id).toObject().value("template").toString();
        if (!name.endsWith(".docx") || QFileInfo(name).fileName() != name) continue;
        hashes.insert("templates/" + name, row.value("sha256").toString().toLatin1());
    }
    return hashes;
}

bool VerifiedEmbeddedTemplate(const LibraryCatalog& catalog, const LibraryEntry& entry)
{
    static const auto hashes = EmbeddedTemplateHashes();
    const auto expected = hashes.value(entry.path);
    if (entry.collection != "contracts" || expected.size() != 64 || !catalog.IsAvailable(entry))
        return false;
    QFile file(catalog.FilePath(entry.path));
    if (!file.open(QIODevice::ReadOnly) || file.size() <= 0 || file.size() > 8 * 1024 * 1024)
        return false;
    return QCryptographicHash::hash(file.readAll(), QCryptographicHash::Sha256).toHex() == expected;
}

QList<LibraryEntry> EmbeddedTemplates(const LibraryCatalog& catalog)
{
    QList<LibraryEntry> result;
    QSet<QString> seen;
    for (const auto& entry : catalog.Entries()) {
        if (!entry.path.startsWith("templates/") || seen.contains(entry.path)
                || !VerifiedEmbeddedTemplate(catalog, entry)) continue;
        seen.insert(entry.path);
        result.append(entry);
    }
    return result;
}

"""


def _replace(text, anchor, replacement):
    if text.count(anchor) != 1:
        raise ValueError("Expected one 1220 libraryworkspace.cpp anchor: " + anchor)
    return text.replace(anchor, replacement)


def adapt_templates(name, text):
    if name != "libraryworkspace.cpp":
        return text

    text = _replace(text, "namespace {\n", _HELPERS)
    category = '    allItem->setData(0, Qt::UserRole, "all");'
    text = _replace(
        text,
        category,
        category
        + r"""
    if (m_collection == "contracts") {
        auto* fillable = new QTreeWidgetItem(m_categories, QStringList(
            QStringLiteral("可填写模板（%1）").arg(EmbeddedTemplates(m_catalog).size())));
        fillable->setData(0, Qt::UserRole, "fillable");
        fillable->setToolTip(0, QStringLiteral("选择模板，填写后另存为 DOCX 工作副本。"));
    }""",
    )

    # In a narrow splitter, the 118px override shrinks the six-character
    # caption below its text width plus the original button padding.
    text = _replace(
        text,
        "m_open->setMinimumWidth(118);",
        "if (articles) m_open->setMinimumWidth(118);",
    )

    # Only entering the template category resets the query. A delayed search
    # from the ordinary listing must not run after the category change.
    switch = "    connect(m_categories, &QTreeWidget::currentItemChanged, this, &LibraryWorkspace::Filter);"
    text = _replace(
        text,
        switch,
        r"""    connect(m_categories, &QTreeWidget::currentItemChanged, this,
            [this, debounce](QTreeWidgetItem* current) {
        if (current && current->data(0, Qt::UserRole).toString() == "fillable") {
            debounce->stop();
            if (!m_search->text().isEmpty()) {
                m_search->clear(); // textChanged immediately runs Filter for the new category.
                return;
            }
        }
        Filter();
    });""",
    )

    loop = "    QList<LibraryEntry> matches;\n    for (const LibraryEntry& entry : m_listing) {"
    text = _replace(
        text,
        loop,
        r"""    QList<LibraryEntry> matches;
    const bool fillable = m_collection == "contracts" && mode == "fillable";
    const auto listing = fillable ? EmbeddedTemplates(m_catalog) : m_listing;
    if (fillable) node->setText(0, QStringLiteral("可填写模板（%1）").arg(listing.size()));
    m_open->setVisible(!fillable);
    m_save->setVisible(!fillable);
    for (const LibraryEntry& entry : listing) {""",
    )

    count = "    if (!m_loadError.isEmpty()) m_count->setText(m_loadError);"
    text = _replace(
        text,
        count,
        count
        + r"""
    else if (fillable && listing.isEmpty())
        m_count->setText(QStringLiteral("未找到通过校验的合同模板，请检查本地资料包。"));
    else if (fillable && !count)
        m_count->setText(QStringLiteral("没有匹配的模板，请清空关键词后重试。"));
    else if (fillable)
        m_count->setText(QStringLiteral("%1 份可填写模板 · 双击模板或点击“填写模板”后另存副本").arg(count));""",
    )

    # Recheck at the point of use as well as on selection. Never hand an
    # embedded template to the system editor or export its raw source.
    enable = '    m_fill->setEnabled(ready && allowed && m_collection=="contracts" && ContractTemplate::IsSupported(m_catalog.FilePath(entry->path)));'
    text = _replace(
        text,
        enable,
        r"""    const bool bundled = entry && entry->path.startsWith("templates/");
    m_fill->setEnabled(ready && allowed && m_collection == "contracts"
        && (!bundled || VerifiedEmbeddedTemplate(m_catalog, *entry))
        && ContractTemplate::IsSupported(m_catalog.FilePath(entry->path)));
    m_fill->setToolTip(m_fill->isEnabled() ? QString() : QStringLiteral("请在左侧“可填写模板”中选择合同。"));""",
    )
    editor = "        m_contractDialogs.Open(m_catalog.FilePath(entry->path), m_catalog.Directory(), m_authorization, this);"
    text = _replace(
        text,
        editor,
        r"""        if (entry->path.startsWith("templates/") && !VerifiedEmbeddedTemplate(m_catalog, *entry)) {
            m_fill->setEnabled(false);
            m_note->setText(QStringLiteral("模板校验失败，请检查本地资料包。"));
            return;
        }
"""
        + editor,
    )
    opening = "    const QString path = m_catalog.FilePath(entry->path);"
    text = _replace(
        text,
        opening,
        r"""    if (m_collection == "contracts" && entry->path.startsWith("templates/")) {
        m_fill->click();
        return;
    }
"""
        + opening,
    )
    saving = "    const QString source = m_catalog.FilePath(entry->path);"
    return _replace(
        text,
        saving,
        r"""    if (m_collection == "contracts" && entry->path.startsWith("templates/")) return;
"""
        + saving,
    )
