"""Prepare a disposable 1220 source tree. The upstream checkout is never edited."""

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
        raise ValueError("Expected one 1220 anchor: " + old)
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
        anchor = "Cancel(QString());\n        succeeded = true;"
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
    if file == "accountclient.h":
        text = change(
            text,
            "signals:\n    void Changed();",
            """signals:
    void HostAction(const QString& action);
    void WorkspaceFeedback(const QString& id, const QString& text);
    void ApplyWorkspaceContent();
    void WorkspaceContentCleared();
    void Changed();""",
        )
    if file == "accountclient.cpp":
        # Never fall through to the independent account's credential selection.
        text = between(
            text,
            '    if (path!="/api/v2/content/public"',
            "\n}\n\nnamespace {",
            "    Q_UNUSED(path); Q_UNUSED(parent); return nullptr;",
        )
        text = change(
            text,
            '    Send("feedback", "/api/v2/feedback", {{"submission_id", submissionId}, {"content", content}});',
            "    emit WorkspaceFeedback(submissionId, content);",
        )
        return change(
            text,
            'if (action == "support-logout" || action == "feedback") credential',
            'if (action == "support-logout") credential',
        )
    if file == "accountwidget.cpp":
        # Retain the actual editor/counter, idempotency, support, and local file UI.
        text = change(
            text,
            "m_submissionId=QUuid::createUuid().toString().mid(1,36);",
            """m_submissionId=m_feedback->property("resumeSubmission").toString();
        m_feedback->setProperty("resumeSubmission", QVariant());
        if (QUuid(m_submissionId).isNull()) m_submissionId=QUuid::createUuid().toString().mid(1,36);
        m_feedback->setProperty("submissionId",m_submissionId);""",
        )
        text = change(text, 'QStringLiteral("有效期至")', 'QStringLiteral("云端会话有效至")')
        text = change(
            text,
            ' : QStringLiteral("退出登录"),content)',
            ' : QStringLiteral("退出财税管家"),content)',
        )
        text = between(
            text,
            "    auto* online=new QPushButton",
            "    connect(files,",
            """    auto* profile=new QPushButton(QStringLiteral("管家账号"),content);
    profile->setObjectName("accountSecondary");
    actions->insertWidget(0,profile);
    connect(profile,&QPushButton::clicked,this,[client] { emit client->HostAction("account"); });
    connect(m_retry,&QPushButton::clicked,this,[client] { emit client->HostAction("refresh"); });
    connect(m_logout,&QPushButton::clicked,this,[client] { emit client->HostAction("logout"); });
    auto* status=Text(QString(),"workspaceContentStatus",content);
    auto* activate=new QPushButton(QStringLiteral("应用新资料"),content);
    activate->setObjectName("applyWorkspaceContent");
    auto* line=new QHBoxLayout();
    line->addWidget(status,1); line->addWidget(activate); layout->insertLayout(layout->count()-1,line);
    connect(activate,&QPushButton::clicked,this,[client] { emit client->ApplyWorkspaceContent(); });
    const auto refresh=[client,status,activate] {
        status->setText(client->property("contentStatus").toString());
        activate->setVisible(client->property("contentReady").toBool());
    };
    connect(client,&AccountClient::Changed,this,refresh); refresh();
    connect(client,&AccountClient::WorkspaceContentCleared,this,[this] {
        RefreshSupportContact();
        auto* image=findChild<QWidget*>("accountSupportImage");
        if (auto* contact=dynamic_cast<AccountPresentation::Image*>(image)) contact->Reload();
    });
""",
        )
        text = change(
            text,
            "    m_submit->setEnabled(!m_client->Busy()",
            """    const bool sending=m_client->property("feedbackSending").toBool();
    const bool allowed=m_client->property("feedbackAllowed").toBool();
    if (!allowed && !sending) m_result->setText(QStringLiteral("暂未获得反馈授权，可刷新账号状态。输入内容会保留在本页。"));
    else if (allowed && m_result->property("noGrant").toBool()) m_result->clear();
    m_result->setProperty("noGrant",!allowed);
    m_submit->setEnabled(allowed && !sending && !m_client->Busy()""",
        )
        text = change(
            text, "m_feedback->setReadOnly(m_client->Busy());", "m_feedback->setReadOnly(sending);"
        )
        text = between(
            text,
            "    const QDateTime expiry=",
            "    UpdateFeedback();",
            """    const auto until=m_client->property("cloudExpiry").toLongLong();
    m_facts[2]->setText(until>0 ? QDateTime::fromMSecsSinceEpoch(until).toString("yyyy-MM-dd HH:mm") : QStringLiteral("未连接"));
    m_facts[3]->setText(QStringLiteral("税参谋 %1").arg(QCoreApplication::applicationVersion()));
    m_status->setText(m_client->Message());
    m_logout->setEnabled(true);
    m_retry->setEnabled(!m_client->property("refreshPending").toBool());
""",
        )
        text = change(
            text,
            'statuses.value(status,QStringLiteral("未登录"))',
            'statuses.value(status,QStringLiteral("本地使用"))',
        )
        return change(
            text,
            'm_client->Username().isEmpty() ? QStringLiteral("—")',
            'm_client->Username().isEmpty() ? QStringLiteral("财税管家成员")',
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
        # With a nested HWND Qt 5 can keep the last enlarged width after restore.
        # Keep the desktop brand slot (145 logical px at factor 1) deterministic.
        text = change(
            text,
            "brand->setMinimumWidth(qRound(145*factor));",
            "brand->setFixedWidth(qRound(145*factor));",
        )
        # Keep the desktop login landing page. Navigation to a module stays
        # under the user's control and does not run again on host placement.
        return text
    if file == "windowreadability.h":
        # A child HWND is never maximized by Qt. Reuse the desktop's exact
        # fitting policy with the embedded client's logical bounds.
        text = change(
            text,
            "if(object==m_window) {",
            """if(object==m_window) {
            if(event->type()==QEvent::DynamicPropertyChange &&
               static_cast<QDynamicPropertyChangeEvent*>(event)->propertyName()=="embeddedHostMaximized")
                Schedule();""",
        )
        return change(
            text,
            "Factor(m_window->contentsRect().size(),m_window->isMaximized())",
            "Factor(m_window->contentsRect().size(),m_window->isMaximized() || "
            'm_window->property("embeddedHostMaximized").toBool())',
        )
    if file == "analysisworkspace.h":
        return change(
            text,
            "    QString ModuleId() const;",
            "    QString ModuleId() const;\n    bool EmbeddedBusy() const;",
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
            "QString AnalysisWorkspace::ModuleId() const",
            """bool AnalysisWorkspace::EmbeddedBusy() const
{
    return m_generating || (m_payslipPanel && m_payslipPanel->Busy());
}

QString AnalysisWorkspace::ModuleId() const""",
        )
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
            "m_status->clear();\n}\n\nvoid SmartTaxWorkspace::OpenReport()",
            'EmbeddedArchive::report(path, "smart-tax", CurrentScenario().title);\n'
            "    m_status->clear();\n}\n\nvoid SmartTaxWorkspace::OpenReport()",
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
            or file
            in (
                "app/dialogs/calculatordialogsession.cpp",
                "app/dialogs/socialcontributiondialog.cpp",
            )
        ) and out.suffix in (".cpp", ".pro", ".h"):
            data = adapt(out.name, data.decode("utf-8")).encode("utf-8")
        if not out.exists() or out.read_bytes() != data:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)


if __name__ == "__main__":
    stage(Path(sys.argv[1]), Path(sys.argv[2]))
