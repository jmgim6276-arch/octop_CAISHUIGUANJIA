#pragma once
// Synthetic, isolated GUI check. No file pickers, export, payroll dispatch or external readers.
#include "mainwindow.h"
#include "libraryworkspace.h"
#include "smarttaxworkspace.h"
#include <QApplication>
#include <QCheckBox>
#include <QComboBox>
#include <QDialog>
#include <QDir>
#include <QDoubleSpinBox>
#include <QLabel>
#include <QListWidget>
#include <QPushButton>
#include <QRadioButton>
#include <QScrollArea>
#include <QSet>
#include <QStackedWidget>
#include <QTabBar>
#include <QTabWidget>
#include <QTableWidget>
#include <QTimer>
#include <QTreeWidget>
#include <cstdio>

namespace NativePageQA {
inline bool snapshot(MainWindow& window, const QString& name)
{
    QApplication::processEvents();
    if (!qEnvironmentVariableIsEmpty("TAX_VIEWPORT_CAPTURE") &&
        (!QDir().mkpath("pages") || !window.grab().save("pages/" + name + ".png"))) return false;
    std::printf("audit page %s\n", qPrintable(name));
    return true;
}

inline bool reachable(QWidget* widget)
{
    if (!widget || !widget->isVisible() || !widget->isEnabled() || widget->size().isEmpty()) return false;
    for (auto* p = widget->parentWidget(); p; p = p->parentWidget()) {
        auto* area = qobject_cast<QScrollArea*>(p);
        if (area && area->widget() && area->widget()->isAncestorOf(widget))
            area->ensureWidgetVisible(widget, 4, 4);
    }
    QApplication::processEvents();
    auto* top = widget->window();
    auto* hit = top->childAt(widget->mapTo(top, widget->rect().center()));
    return hit && (hit == widget || widget->isAncestorOf(hit));
}

inline bool smartTax(MainWindow& window, QWidget* page)
{
    auto* smart = page->findChild<SmartTaxWorkspace*>();
    auto* home = page->findChild<QWidget*>("smartTaxHome");
    auto* detail = page->findChild<QWidget*>("smartTaxDetail");
    auto* tabs = page->findChild<QTabBar*>("smartTaxScenario");
    if (!smart || !home || !detail || !tabs) return false;
    QString active;
    QObject observer;
    QObject::connect(smart, &SmartTaxWorkspace::ScenarioChanged, &observer,
                     [&](const QString& id) { active = id; });
    smart->SetSearchQuery(QString());
    smart->ShowHome();
    QApplication::processEvents();
    if (!snapshot(window, "smart-home")) return false;
    int cards = 0;
    QSet<QString> visited;
    auto* grid = home->findChild<QWidget*>("smartTaxCategoryGrid");
    if (!grid) return false;
    for (auto* card : grid->findChildren<QPushButton*>()) {
        if (!card->objectName().startsWith("smartTaxCategory_")) continue;
        const auto ids = card->property("scenarioIds").toStringList();
        std::printf("audit card %s scenarios=%d\n", qPrintable(card->objectName()), ids.size());
        if (ids.isEmpty() || !reachable(card)) return false;
        ++cards;
        card->click();
        QApplication::processEvents();
        if (ids.contains("equity-income")) {
            // Both original modes share one embedded form, outside smartTaxDetail.
            auto* equity = page->findChild<QDialog*>("qgqDialog");
            if (!equity || equity->isWindow() || !equity->isVisible()) return false;
            for (const auto& id : ids) {
                const QString suffix = id == "dividend" ? "0" : "1";
                auto* radio = equity->findChild<QRadioButton*>("calculatorInput_equity-income_mode_choice_" + suffix);
                if (!reachable(radio)) return false;
                radio->click();
                if (!radio->isChecked() || !snapshot(window, "smart-" + id)) return false;
                visited.insert(id);
            }
            equity->reject();
        } else {
            if (!ids.contains(active) || !detail->isVisible() || home->isVisible()) return false;
            for (const auto& id : ids) {
                int tab = -1;
                for (int i = 0; i < tabs->count(); ++i)
                    if (tabs->tabData(i).toString() == id) tab = i;
                const bool useTab = tabs->isVisible() && tab >= 0 && tabs->currentIndex() != tab;
                std::printf("audit scenario %s route=%s\n", qPrintable(id),
                            active == id ? "card" : useTab ? "tab" : "OpenScenario");
                if (active != id) {
                    if (useTab) tabs->setCurrentIndex(tab);
                    else if (!smart->OpenScenario(id)) return false;
                }
                QApplication::processEvents();
                if (active != id || !detail->isVisible() || detail->size().isEmpty()) return false;
                bool hasAction = false;
                for (auto* button : detail->findChildren<QAbstractButton*>())
                    if (button->isVisible() && button->isEnabled() && !button->size().isEmpty()) {
                        hasAction = true;
                        break;
                    }
                if (!hasAction || !snapshot(window, "smart-" + id)) return false;
                visited.insert(id);
            }
            smart->ShowHome();
        }
        QApplication::processEvents();
        if (!home->isVisible()) return false;
    }
    std::printf("audit smart-tax cards=%d scenarios=%d\n", cards, visited.size());
    return cards == 24 && visited.size() == 54;
}

inline bool financial(MainWindow& window, QWidget* page)
{
    const auto metrics = page->findChildren<QWidget*>("financialOverviewCard");
    const auto groups = page->findChildren<QWidget*>("financialParameterGroup");
    if (metrics.size() != 8 || groups.size() != 4 ||
        !reachable(page->findChild<QPushButton*>("financialImportButton"))) return false;
    for (auto* metric : metrics) if (!metric->isVisible()) return false;
    for (auto* group : groups) {
        const auto options = group->findChildren<QRadioButton*>("financialParameterChoice");
        QRadioButton* current = nullptr;
        for (auto* option : options) if (option->isChecked()) current = option;
        if (!current || options.size() < 2) return false;
        auto* other = current == options.first() ? options.last() : options.first();
        if (!reachable(other)) return false;
        other->click();
        if (!other->isChecked() || current->isChecked()) return false;
        current->click();
        if (!current->isChecked()) return false;
    }
    return snapshot(window, "financial-8-metrics-4-groups");
}

inline bool invoices(MainWindow& window, QWidget* page)
{
    auto* tabs = page->findChild<QTabWidget*>("invoiceWorkflowTabs");
    if (!tabs || tabs->count() != 3 || !tabs->isVisible()) return false;
    const int current = tabs->currentIndex();
    for (int i = 0; i < tabs->count(); ++i) {
        tabs->setCurrentIndex(i);
        QApplication::processEvents();
        auto* pane = tabs->currentWidget();
        if (!pane || !pane->isVisible()) return false;
        if (i == 0) {
            for (const auto* name : {"invoiceBatchMergeGroup", "invoiceBatchReimbursementGroup",
                                     "invoiceBatchExcelGroup", "invoiceBatchConvertGroup"}) {
                auto* group = pane->findChild<QWidget*>(name);
                if (!group || !group->isVisible()) return false;
            }
            auto* crop = pane->findChild<QCheckBox*>("invoiceBatchSmartCrop");
            if (!reachable(crop)) return false;
            const bool prior = crop->isChecked();
            crop->click();
            if (prior == crop->isChecked()) return false;
            crop->click();
        } else if (i == 1) {
            for (const auto* side : {"Purchase", "Sales"}) {
                auto* table = pane->findChild<QTableWidget*>(QString("invoice") + side + "DetailsTable");
                if (!table || !table->isVisible() ||
                    !reachable(pane->findChild<QPushButton*>(QString("invoiceImport") + side))) return false;
            }
            auto* industry = pane->findChild<QComboBox*>("invoiceIndustrySelect");
            auto* model = page->findChild<QComboBox*>("analysisIndustrySelect");
            if (!reachable(industry) || !model || industry->count() < 2) return false;
            const int old = industry->currentIndex();
            industry->setCurrentIndex(old == 1 ? 0 : 1);
            if (model->currentIndex() != industry->currentIndex()) return false;
            industry->setCurrentIndex(old);
        } else {
            auto* send = pane->findChild<QPushButton*>("payslipSend");
            auto* table = pane->findChild<QTableWidget*>("payslipTable");
            if (!send || send->isEnabled() || !table || !table->isVisible() || table->rowCount() ||
                !reachable(pane->findChild<QPushButton*>("payslipImport"))) return false;
        }
        if (!snapshot(window, "invoices-" + QString::number(i))) return false;
    }
    tabs->setCurrentIndex(current);
    return true;
}

inline bool library(MainWindow& window, QWidget* page, bool contracts)
{
    auto* categories = page->findChild<QTreeWidget*>("libraryCategories");
    auto* files = page->findChild<QTreeWidget*>("libraryFiles");
    if (!categories || categories->topLevelItemCount() < 2 || !files) return false;
    auto* all = categories->topLevelItem(0);
    categories->setCurrentItem(all);
    if (files->topLevelItemCount() != (contracts ? 1367 : 149)) return false;
    auto* first = categories->topLevelItem(contracts ? categories->topLevelItemCount() - 1 : 1);
    if (!contracts) {
        if (!first->childCount()) return false;
        first->setExpanded(true);
        categories->setCurrentItem(first->child(0));
        auto* pdf = page->findChild<QLabel*>("libraryPdfPage");
        if (files->topLevelItemCount() != 1 || !pdf || !pdf->isVisible() ||
            !pdf->pixmap() || pdf->pixmap()->isNull() || !snapshot(window, "library-pdf")) return false;
        first->setExpanded(false);
    } else {
        auto* grid = page->findChild<QListWidget*>("libraryContractGrid");
        auto* next = page->findChild<QPushButton*>("libraryNextPage");
        auto* back = page->findChild<QPushButton*>("libraryPreviousPage");
        if (!grid || grid->count() != 10 || !reachable(next)) return false;
        const auto id = grid->item(0)->data(Qt::UserRole);
        next->click();
        if (grid->count() != 10 || grid->item(0)->data(Qt::UserRole) == id ||
            !reachable(back) || !snapshot(window, "contracts-page-2")) return false;
        back->click();
        if (grid->count() != 10 || grid->item(0)->data(Qt::UserRole) != id ||
            first->data(0, Qt::UserRole + 1).toString() != QStringLiteral("原版模板")) return false;
        categories->setCurrentItem(first);
        if (grid->count() != 9 || !reachable(page->findChild<QPushButton*>("libraryFillTemplate")) ||
            !snapshot(window, "contracts-templates")) return false;
    }
    categories->setCurrentItem(all);
    return files->topLevelItemCount() == (contracts ? 1367 : 149);
}

inline bool reports(MainWindow& window, QStackedWidget* stack)
{
    QPushButton* center = nullptr;
    for (auto* button : window.findChildren<QPushButton*>("secondaryNavigation"))
        if (button->text() == QStringLiteral("报告中心")) center = button;
    if (!reachable(center)) return false;
    center->click();
    QApplication::processEvents();
    auto* page = stack->currentWidget();
    if (!page || page->objectName() != "reportCenterPage" || !page->isVisible()) return false;
    for (const auto* key : {"financial", "tax", "invoices", "closure", "equity"}) {
        auto* box = page->findChild<QCheckBox*>(QString("reportInclude_") + key);
        if (!reachable(box)) return false;
        const bool previous = box->isChecked();
        box->click();
        if (box->isChecked() == previous) return false;
        box->click();
    }
    auto* equity = page->findChild<QCheckBox*>("reportInclude_equity");
    auto* table = page->findChild<QTableWidget*>("integratedShareholders");
    auto* generate = page->findChild<QPushButton*>("integratedGenerate");
    auto* html = page->findChild<QRadioButton*>("integratedFormatHtml");
    auto* word = page->findChild<QRadioButton*>("integratedFormatWord");
    if (!equity || !table || table->rowCount() != 2 || !generate || !html || !word) return false;
    equity->setChecked(true);
    auto* first = qobject_cast<QDoubleSpinBox*>(table->cellWidget(0, 1));
    auto* second = qobject_cast<QDoubleSpinBox*>(table->cellWidget(1, 1));
    if (!first || !second || !table->isVisible()) return false;
    first->setValue(60);
    second->setValue(39);
    if (generate->isEnabled()) return false;
    second->setValue(40);
    if (!reachable(word)) return false;
    word->click();
    if (!word->isChecked() || !reachable(html)) return false;
    html->click();
    const bool ready = html->isChecked() && reachable(generate) && snapshot(window, "report-center");
    first->setValue(0);
    second->setValue(0);
    return ready && !generate->isEnabled();
}
} // namespace NativePageQA

inline bool checkNativePages(MainWindow& window)
{
    auto* modules = window.findChild<QListWidget*>("moduleList");
    auto* stack = window.findChild<QStackedWidget*>("workspaceStack");
    if (!modules || modules->count() != 5 || !stack) return false;
    bool ok = true;
    QTimer guard;
    QObject::connect(&guard, &QTimer::timeout, &guard, [&] {
        if (auto* dialog = qobject_cast<QDialog*>(QApplication::activeModalWidget())) {
            std::printf("FAIL unexpected modal %s\n", qPrintable(dialog->objectName()));
            ok = false;
            dialog->reject();
        }
    });
    guard.start(100);
    QSet<QString> visited;
    for (int i = 0; i < modules->count(); ++i) {
        auto* item = modules->item(i);
        const QString id = item->data(Qt::UserRole).toString();
        std::printf("audit module %s\n", qPrintable(id));
        modules->setCurrentRow(i);
        modules->itemClicked(item); // Reopen the active module after secondary navigation.
        QApplication::processEvents();
        auto* page = stack->currentWidget();
        bool pass = false;
        if (page && page->isVisible()) {
            if (id == "smart-tax") pass = NativePageQA::smartTax(window, page);
            if (id == "financial-statements") pass = NativePageQA::financial(window, page);
            if (id == "purchase-sales-invoices") pass = NativePageQA::invoices(window, page);
            if (id == "tax-library" || id == "contract-library")
                pass = NativePageQA::library(window, page, id == "contract-library");
        }
        if (!pass) std::printf("FAIL module %s\n", qPrintable(id));
        else visited.insert(id);
    }
    if (!NativePageQA::reports(window, stack)) {
        std::printf("FAIL report-center\n");
        ok = false;
    }
    return ok && visited.size() == 5;
}
