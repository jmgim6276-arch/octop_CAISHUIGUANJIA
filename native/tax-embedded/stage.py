"""Prepare a disposable 1219 source tree. The upstream checkout is never edited."""

import subprocess
import sys
from pathlib import Path

from templates_adapter import adapt_templates

# Result-only writes. In the two dual-purpose panels, the first writer saves
# a blank import template. Exclude input data, raw invoices and email previews.
CALCULATION_FILES = {
    "affiliationpanel.h": "建筑业挂靠测算",
    "businessentitypanel.h": "开公司类型选择",
    "capitalreductionpanel.cpp": "企业减资测算",
    "individualtaxpanel.h": "个体户测算",
    "intermediarypanel.h": "居间费详细报告",
    "invoicetaxpanel.h": "开票缴税测算",
    "loaninterestpanel.h": "借款利息测算",
    "monthlypayrollpanel.cpp": "逐月工资测算",
    "personalinvoicepanel.h": "个人开票测算",
    "procurementpanel.h": "采购比价",
    "calculatordialogsession.cpp": "智能算税测算单",
}


def change(text, old, new):
    if text.count(old) != 1:
        raise ValueError("Expected one 1219 anchor: " + old)
    return text.replace(old, new)


def between(text, first, last, replacement=""):
    start = text.index(first)
    return text[:start] + replacement + text[text.index(last, start) :]


def adapt(file, text):
    if file == "socialcontributiondialog.cpp":
        # The original lookup link has a 95 x 21 logical pixel cell directly
        # beside the first field. Use pixel units like the other table buttons.
        return change(
            text,
            "QPushButton{color:#0961d8;border:0;background:transparent;text-align:left;padding:0;}",
            "QPushButton{color:#0961d8;border:0;background:transparent;text-align:left;padding:0;font-size:14px;}",
        )
    if file == "libraryworkspace.cpp":
        return adapt_templates(file, text)
    if file in CALCULATION_FILES:
        expected = 2 if file in ("capitalreductionpanel.cpp", "monthlypayrollpanel.cpp") else 1
        if text.count("file.commit()") != expected:
            raise ValueError("Unexpected result writers in " + file)
        before, after = text.rsplit("file.commit()", 1)
        title = CALCULATION_FILES[file]
        return (
            '#include "archive.h"\n'
            + before.lstrip("\ufeff")
            + f'EmbeddedArchive::commit(file, path, QStringLiteral("{title}"))'
            + after
        )
    if file == "invoiceturnoverpanel.h":
        anchor = 'Cancel(QStringLiteral("已生成商品周转 Excel：%1").arg(destination));'
        call = 'EmbeddedArchive::report(destination, "invoice", QStringLiteral("商品周转分析"));'
        return '#include "archive.h"\n' + change(
            text.lstrip("\ufeff"), anchor, call + "\n        " + anchor
        )
    if file == "caishui-ui-shell.pro":
        return (
            text
            + """
DEFINES += CAISHUI_ACCOUNT_CLIENT
SOURCES += accountclient.cpp accounttransport.cpp accountstore.cpp accountwidget.cpp
HEADERS += winhttpconnections.h trialfingerprint.h accountclient.h accounttransport.h accountstore.h accountwidget.h accountpresentation.h workauthorization.h
include(payslipaccount.pri)
RESOURCES += account.qrc
LIBS += -lwinhttp -lcrypt32 -lbcrypt
"""
        )
    if file in ("accountclient.h", "payslipaccountservice.h"):
        return change(text, "private:", "private:\n    friend class EmbeddedAccount;")
    if file == "mainwindow.cpp":
        text = change(text, "m_payslipService = payslipService;", "m_payslipService = nullptr;")
        text = between(
            text,
            '    if (auto* invoices = FindWorkspace("purchase-sales-invoices"))',
            "    auto apply = [this]() {",
            """    auto bindPayroll = [this, client, payslipService]() {
        auto* service = client->HasSession() ? payslipService : nullptr;
        if (m_payslipService == service) return;
        m_payslipService = service;
        if (auto* invoices = FindWorkspace("purchase-sales-invoices"))
            invoices->SetPayslipService(service);
    };
    connect(client, &AccountClient::Changed, this, bindPayroll);
    bindPayroll();
""",
        )
        return change(text, "apply(); ShowAccountPage();", "apply();")
    if file == "accountwidget.cpp":
        # Keep the original facts, support information and local file picker.
        # No privileged buttons, password prompts or stand-alone feedback flow.
        text = between(text, "    auto* heading=new QHBoxLayout();", "    auto* contact=new ")
        text = between(text, "    m_retry=new QPushButton", "    auto* files=")
        text = between(text, "    m_logout=new QPushButton", "    if (supportView) { actions->")
        text = between(text, "    connect(m_feedback,", "    connect(files,")
        text = between(text, "void AccountWidget::UpdateFeedback()", "void AccountWidget::Update()")
        text = between(
            text,
            "    const int modules=info.",
            "    UpdateFeedback();",
            '    m_facts[3]->setText(QStringLiteral("税参谋 %1").arg(QCoreApplication::applicationVersion()));\n'
            "    m_status->setText(m_client->Message());\n",
        )
        text = change(text, "    UpdateFeedback();", "")
        return change(
            text,
            'statuses.value(status,QStringLiteral("未登录"))',
            'statuses.value(status,QStringLiteral("本地使用"))',
        )
    if file == "analysisreview.h":
        return change(
            text,
            "QString invoiceWarning;",
            "QString invoiceWarning, archiveCompany, archiveCreditCode;",
        )
    if file == "legacybusinessanalysisadapter.cpp":
        text = '#include "archive.h"\n' + text.lstrip("\ufeff")
        return change(
            text,
            "validation.invoicePreview = InvoiceProcessingPreview(m_impl->validatedInvoices);",
            "validation.invoicePreview = InvoiceProcessingPreview(m_impl->validatedInvoices);\n"
            "        validation.invoicePreview.archiveCompany = m_impl->validatedInvoices.companyName;\n"
            "        validation.invoicePreview.archiveCreditCode = EmbeddedArchive::taxpayer(m_impl->validatedInvoices);",
        )
    if file == "integratedreportdocument.h":
        return change(
            text,
            "struct IntegratedReportDraft {",
            "struct IntegratedReportDraft {\n    QString archiveCompany, archiveCreditCode;",
        )
    if file == "integratedreportgenerator.h":
        text = '#include "archive.h"\n' + text.lstrip("\ufeff")
        text = change(
            text,
            "invoiceCompany=KnownCompany(invoices.companyName);",
            "draft.archiveCreditCode=EmbeddedArchive::taxpayer(invoices);\n"
            "                    invoiceCompany=KnownCompany(invoices.companyName);",
        )
        return change(
            text,
            "draft.company=company.isEmpty()?",
            "draft.archiveCompany=company;\n        draft.company=company.isEmpty()?",
        )
    if file in ("integratedreportpage.h", "analysisworkspace.cpp", "smarttaxworkspace.cpp"):
        text = '#include "archive.h"\n' + text.lstrip("\ufeff")
    if file == "integratedreportpage.h":
        return change(
            text,
            "m_reportPath=task->destination;",
            """m_reportPath=task->destination;
                EmbeddedArchive::report(m_reportPath, "integrated", QStringLiteral("综合分析报告"),
                    task->draft.archiveCompany, {}, task->draft.archiveCreditCode);""",
        )
    if file == "analysisworkspace.cpp":
        text = change(
            text,
            "m_generatedFile = m_inlinePreview->ReportPath();",
            """m_generatedFile = m_inlinePreview->ReportPath();
        if (m_invoicePanel) {
            const auto title = QStringLiteral("发票分析报告");
            EmbeddedArchive::report(m_generatedFile, "invoice", title, m_invoicePreview.archiveCompany,
                                    {}, m_invoicePreview.archiveCreditCode);
            if (QFileInfo(reportPath).isDir())
                EmbeddedArchive::report(QDir(reportPath).filePath(title + ".pptx"), "invoice", title,
                                        m_invoicePreview.archiveCompany, {}, m_invoicePreview.archiveCreditCode);
        }""",
        )
        text = change(
            text,
            "m_pendingFormat = request.format;",
            """m_pendingFormat = request.format;
    setProperty("archiveReportType", request.reportType);""",
        )
        return change(
            text,
            "m_generatedFile = file.absoluteFilePath();",
            """m_generatedFile = file.absoluteFilePath();
    EmbeddedArchive::report(m_generatedFile, "financial", property("archiveReportType").toString()=="tax"
        ? QStringLiteral("税务体检报告") : QStringLiteral("财务体检报告"), m_financialPreview.company, m_financialPreview.period);""",
        )
    if file == "smarttaxworkspace.cpp":
        anchor = "m_resultHtml=result.reportHtml.isEmpty()?summary:result.reportHtml;"
        text = change(
            text,
            anchor,
            anchor
            + """
    if (!result.reportHtml.isEmpty() && m_authorization && m_authorization->Allows("smart-tax"))
        EmbeddedArchive::calculation(CurrentScenario().title, result.reportHtml);""",
        )
        text = change(
            text,
            "if(!file.open(QIODevice::WriteOnly) || file.write(bytes)!=bytes.size() || !file.commit())return;",
            "if(!file.open(QIODevice::WriteOnly) || file.write(bytes)!=bytes.size() || "
            "!EmbeddedArchive::commit(file, path, CurrentScenario().title))return;",
        )
        text = change(
            text,
            "m_status->setText(QDir::toNativeSeparators(path));",
            'EmbeddedArchive::report(path, "smart-tax", CurrentScenario().title);\n'
            "    m_status->setText(QDir::toNativeSeparators(path));",
        )
        text = change(
            text,
            "(new IntermediaryUi::ReportDialog(m_resultHtml,this))->show();",
            "EmbeddedArchive::calculation(CurrentScenario().title, m_resultHtml);\n"
            "        (new IntermediaryUi::ReportDialog(m_resultHtml,this))->show();",
        )
        return change(
            text,
            "if(!QDesktopServices::openUrl(QUrl::fromLocalFile(path))) {",
            'EmbeddedArchive::report(path, "smart-tax", CurrentScenario().title);\n'
            "    if(!QDesktopServices::openUrl(QUrl::fromLocalFile(path))) {",
        )
    return text


def stage(source, target):
    if target.resolve() == source.resolve() or source.resolve() in target.resolve().parents:
        raise ValueError("Build directory must be outside upstream.")
    files = subprocess.check_output(
        [
            "git",
            "-C",
            str(source),
            "ls-files",
            "-z",
            "--",
            "app",
            "pdf-parser",
            "packaging/stage_help_assets.py",
            ":(top,glob)*.cpp",
            ":(top,glob)*.h",
        ]
    )
    for file in files.decode().split("\0"):
        if not file:
            continue
        out = target / file
        data = (source / file).read_bytes()
        if (
            out.parent == target / "app"
            or file in ("app/dialogs/calculatordialogsession.cpp", "app/dialogs/socialcontributiondialog.cpp")
        ) and out.suffix in (".cpp", ".pro", ".h"):
            data = adapt(out.name, data.decode("utf-8")).encode("utf-8")
        if not out.exists() or out.read_bytes() != data:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)


if __name__ == "__main__":
    stage(Path(sys.argv[1]), Path(sys.argv[2]))
