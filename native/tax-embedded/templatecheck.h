#pragma once
// Offline QA only, using the shipped 1220 library and a synthetic application session.
#include "libraryworkspace.h"
#include "mainwindow.h"
#include "contentcatalog.h"
#include <QApplication>
#include <QCryptographicHash>
#include <QFile>
#include <QLabel>
#include <QLineEdit>
#include <QJsonArray>
#include <QJsonDocument>
#include <QListWidget>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QSet>
#include <QStyleOptionButton>
#include <QTableWidget>
#include <QTemporaryDir>
#include <QTimer>
#include <QTreeWidget>
#include <QtGui/private/qzipreader_p.h>
#include <cstdio>

// Measure the styled content box, excluding borders and padding.
inline bool singleLineFits(QPushButton* button)
{
    QStyleOptionButton option;
    option.initFrom(button);
    option.text = button->text();
    const auto box = button->style()->subElementRect(QStyle::SE_PushButtonContents, &option, button);
    const auto metrics = button->fontMetrics();
    std::printf("button %s width=%d available=%d\n", qPrintable(button->objectName()),
                metrics.width(button->text()), box.width());
    if (!qEnvironmentVariableIsEmpty("TAX_VIEWPORT_CAPTURE"))
        button->grab().save("button-" + button->objectName() + ".png");
    return metrics.width(button->text()) <= box.width() &&
           metrics.tightBoundingRect(button->text()).height() <= box.height();
}

// Model a server snapshot with synthetic metadata and the nine permitted
// fixture documents. No independent account files or network are involved.
inline bool checkPublishedTemplates(const QTemporaryDir& dir, const LibraryCatalog& catalog,
                                    const QStringList& ids, WorkAuthorization& auth)
{
    struct Restore {
        ContentCatalog::Snapshot previous = ContentCatalog::Current();
        ~Restore() { ContentCatalog::Current() = previous; }
    } restore;
    auto& state = ContentCatalog::Current();
    state.directory = dir.path();
    state.allowBundledFallback = false;
    {
        LibraryWorkspace blocked("contracts");
        if (blocked.VisibleEntryCount() != 1358) return false;
    }
    state.allowBundledFallback = true;
    QFile file(":/contracts/templates.json");
    if (!file.open(QIODevice::ReadOnly)) return false;
    const auto definitions = QJsonDocument::fromJson(file.readAll()).array();
    for (int i = 0; i < ids.size(); ++i) {
        const auto* entry = catalog.Find(ids.at(i));
        if (!entry) return false;
        const auto path = catalog.FilePath(entry->path);
        QFile input(path);
        if (!input.open(QIODevice::ReadOnly)) return false;
        const QString hash = QString::fromLatin1(QCryptographicHash::hash(
            input.readAll(), QCryptographicHash::Sha256).toHex());
        if (!QFile::copy(path, dir.filePath(hash))) return false;
        QJsonObject info;
        for (const auto& row : definitions)
            if (row.toObject().value("sha256").toString() == hash) info = row.toObject();
        if (info.isEmpty()) return false;
        info.insert("group", QStringLiteral("原版模板"));
        info.insert("category", QStringLiteral("原版合同与报表模板"));
        const auto key = QString("qa-template-%1").arg(i);
        state.entries.insert(key, QJsonObject{{"key", key}, {"kind", "contract"},
            {"title", entry->title}, {"catalog", info}, {"sha256", hash},
            {"bytes", int(input.size())}, {"state", "published"}});
    }
    for (bool withdrawn : {false, true}) {
        if (withdrawn) state.entries["qa-template-0"].insert("state", "unavailable");
        LibraryWorkspace page("contracts");
        page.SetAuthorization(&auth);
        auto* tree = page.findChild<QTreeWidget*>("libraryCategories");
        auto* files = page.findChild<QTreeWidget*>("libraryFiles");
        auto* fill = page.findChild<QPushButton*>("libraryFillTemplate");
        if (!tree || !files || !fill || page.VisibleEntryCount() != 1367) return false;
        tree->setCurrentItem(tree->topLevelItem(tree->topLevelItemCount() - 1));
        if (page.VisibleEntryCount() != 9) return false;
        for (int i = 0; i < 9; ++i) {
            auto* row = files->topLevelItem(i);
            if (row->data(0, Qt::UserRole).toString() != QString("published-qa-template-%1").arg(i))
                return false;
            files->setCurrentItem(row);
            const bool allowed = !withdrawn || i != 0;
            if (fill->isEnabled() != allowed) return false;
            int actions = 0;
            for (auto* button : page.findChildren<QPushButton*>()) {
                if (button->text() != QStringLiteral("系统程序预览") &&
                    button->text() != QStringLiteral("下载工作副本…")) continue;
                if (button->isHidden() || button->isEnabled() != allowed) return false;
                ++actions;
            }
            if (actions != 2) return false;
        }
    }
    std::printf("audit templates published=9 total=1367 duplicate=0 withdrawnBlocked=1 fallbackDisabled=1\n");
    return true;
}

inline bool checkTemplates(MainWindow& window, WorkAuthorization& auth)
{
    auto* modules = window.findChild<QListWidget*>("moduleList");
    if (!modules) return false;
    for (int i = 0; i < modules->count(); ++i)
        if (modules->item(i)->data(Qt::UserRole).toString() == "contract-library")
            modules->setCurrentRow(i);
    QApplication::processEvents();
    auto* grid = window.findChild<QListWidget*>("libraryContractGrid");
    if (!grid || !grid->isVisible()) return false;
    LibraryWorkspace* page = nullptr;
    for (auto* p = grid->parentWidget(); p && !page; p = p->parentWidget())
        page = qobject_cast<LibraryWorkspace*>(p);
    if (!page) return false;
    auto* categories = page->findChild<QTreeWidget*>("libraryCategories");
    auto* files = page->findChild<QTreeWidget*>("libraryFiles");
    auto* fill = page->findChild<QPushButton*>("libraryFillTemplate");
    if (!categories || !files || !fill || categories->topLevelItemCount() < 2) return false;
    auto* all = categories->topLevelItem(0);
    auto* templates = categories->topLevelItem(categories->topLevelItemCount() - 1);
    if (templates->data(0, Qt::UserRole + 1).toString() != QStringLiteral("原版模板") ||
        templates->childCount() != 1 ||
        templates->child(0)->data(0, Qt::UserRole + 1).toString() != QStringLiteral("原版合同与报表模板")) return false;
    categories->setCurrentItem(all);
    if (page->VisibleEntryCount() != 1367) return false;
    QStringList ids;
    QSet<QString> ordinary;
    for (int i = 0; i < files->topLevelItemCount(); ++i)
        ordinary.insert(files->topLevelItem(i)->data(0, Qt::UserRole).toString());
    auto* search = page->findChild<QLineEdit*>("librarySearch");
    auto* count = page->findChild<QLabel*>("libraryCount");
    if (!search || !count) return false;
    const QString unrelated = QStringLiteral("无关关键词-QA1220");
    search->setText(unrelated);
    if (page->VisibleEntryCount() != 0) return false;
    categories->setCurrentItem(templates);
    if (!search->text().isEmpty() || page->VisibleEntryCount() != 9) return false;
    search->setText(unrelated);
    if (page->VisibleEntryCount() != 0 || grid->count() || fill->isEnabled() ||
        !count->text().contains(QStringLiteral("清空关键词")) ||
        count->text().contains(QStringLiteral("查看全部"))) return false;
    search->clear();
    QApplication::processEvents();
    if (!singleLineFits(fill)) return false;
    if (categories->currentItem() != templates || page->VisibleEntryCount() != 9 || grid->count() != 9) return false;
    std::printf("template ordinary=0 enter=9 search=0 clear=9\n");
    if (ordinary.size() != 1367) return false;

    LibraryCatalog catalog;
    QFile definitions(":/contracts/templates.json");
    if (!catalog.Load() || !definitions.open(QIODevice::ReadOnly)) return false;
    QSet<QByteArray> approved;
    for (const auto& row : QJsonDocument::fromJson(definitions.readAll()).array())
        approved.insert(row.toObject().value("sha256").toString().toLatin1());
    if (approved.size() != 9) return false;
    for (int i = 0; i < grid->count(); ++i) {
        grid->setCurrentRow(i);
        const QString id = grid->item(i)->data(Qt::UserRole).toString();
        const auto* entry = catalog.Find(id);
        ids.append(id);
        if (!ordinary.remove(id) || !entry || !entry->path.startsWith("templates/") ||
            !fill->isVisible() || !fill->isEnabled() || !files->currentItem() ||
            files->currentItem()->data(0, Qt::UserRole).toString() != id) return false;
        QFile source(catalog.FilePath(entry->path));
        if (!source.open(QIODevice::ReadOnly) ||
            !approved.remove(QCryptographicHash::hash(source.readAll(), QCryptographicHash::Sha256).toHex()))
            return false;
    }

    if (ordinary.size() != 1358) return false;
    categories->setCurrentItem(templates->child(0));
    if (page->VisibleEntryCount() != 9 || grid->count() != 9) return false;
    QTemporaryDir output;
    if (!output.isValid() || !approved.isEmpty()) return false;
    WorkAuthorization denied;
    denied.Deny();
    page->SetAuthorization(&denied);
    const bool blocked = !fill->isEnabled();
    page->SetAuthorization(&auth);
    if (!blocked || !fill->isEnabled()) return false;
    const QString path = output.filePath("synthetic.docx");
    const QString marker = QStringLiteral("QA-FICTION-1220");
    grid->setCurrentRow(0);
    // Exercise the real modal entry twice. SaveTo bypasses only the native file picker.
    for (bool cancel : {true, false}) {
        bool completed = false;
        QObject scope;
        QTimer::singleShot(0, &scope, [&] {
            auto* modal = qobject_cast<QDialog*>(QApplication::activeModalWidget());
            auto* editor = qobject_cast<ContractTemplateDialog*>(modal);
            if (editor && editor->SourceCurrent()) {
                auto* fields = editor->findChild<QTableWidget*>("contractFields");
                auto* generate = editor->findChild<QPushButton*>("contractGenerate");
                auto* save = editor->findChild<QPushButton*>("contractSave");
                auto* preview = editor->findChild<QPlainTextEdit*>("contractPreview");
                if (fields && fields->rowCount() && generate && save && preview) {
                    fields->item(0, 1)->setText(marker);
                    if (cancel) {
                        completed = !save->isEnabled();
                    } else {
                        for (int i = 1; i < fields->rowCount(); ++i)
                            fields->item(i, 2)->setCheckState(Qt::Checked);
                        generate->click();
                        QString error;
                        completed = save->isEnabled() && preview->toPlainText().contains(marker) &&
                                    editor->SaveTo(path, error) && editor->SourceCurrent();
                    }
                }
            }
            if (modal) modal->reject();
        });
        fill->click();
        if (!completed || QFile::exists(path) == cancel) return false;
    }
    QZipReader saved(path);
    const auto xml = saved.fileData("word/document.xml");
    if (saved.status() != QZipReader::NoError || !xml.contains(marker.toUtf8())) return false;
    categories->setCurrentItem(all);
    if (page->VisibleEntryCount() != 1367) return false;
    if (!checkPublishedTemplates(output, catalog, ids, auth)) return false;
    std::printf("audit templates ordinary=1358 verified=9 denied=1 cancelled=1 docx=1 sourceUnchanged=1\n");
    return true;
}
