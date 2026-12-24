// Separate QA target. No test commands are accepted by the embedded application.
#include "archive.h"
#include "cloud.h"
#include "accountwidget.h"
#include "smarttaxworkspace.h"
#include "invoiceimportcontroller.h"
#include <QApplication>
#include <QCheckBox>
#include <QDesktopServices>
#include <QDir>
#include <QLabel>
#include <QLineEdit>
#include <QJsonDocument>
#include <QPushButton>
#include <QTableWidget>
#include <QTextBrowser>
#include <QThread>
#include <windows.h>

int main(int argc, char** argv) {
    if (argc != 1 || GetFileType(GetStdHandle(STD_INPUT_HANDLE)) != FILE_TYPE_PIPE) return 1;
    QByteArray input;
    while (!input.contains('\n')) {
        char part[4096];
        DWORD count = 0;
        if (!ReadFile(GetStdHandle(STD_INPUT_HANDLE), part, sizeof(part), &count, nullptr) ||
            !count || input.size() + count > 65536) return 2;
        input.append(part, int(count));
    }
    const auto config = QJsonDocument::fromJson(input).object();
    const auto cloud = config["cloud"].toObject();
    const QUrl origin(cloud["origin"].toString());
    if (origin.scheme() != "http" || origin.host() != "127.0.0.1") return 3;
    QStandardPaths::setTestModeEnabled(true);
    QApplication app(argc, argv);
    app.setApplicationName("TaxAdvisor-EmbeddedQA");
    const auto customer = config["customer_id"].toString();
    if (!EmbeddedArchive::initialize(config["archive_dir"].toString(), customer)
        || EmbeddedArchive::initialize(config["archive_dir"].toString(), "other")) return 4;

    WorkAuthorization auth;
    auth.Grant({"smart-tax", "purchase-sales-invoices"}, 15000);
    if (!auth.BeginSession()) return 5;
    EmbeddedAccount account(&auth, customer);
    AccountWidget page(&account.client);
    account.apply(cloud);
    if (!account.client.HasSession() || page.findChild<QPushButton*>("accountOnlineLogin")) return 6;
    bool seen = false;
    for (const auto label : page.findChildren<QLabel*>("accountFactValue"))
        if (!label->text().isEmpty() && label->text() == account.client.Username()) seen = true;
    if (!seen) return 7;

    InvoiceAnalysisResult invoices;
    InvoiceRecord buy, sell;
    buy.buyerTaxId = sell.sellerTaxId = "91123456789012345X";
    buy.sellerTaxId = sell.buyerTaxId = "91123456789012345Y";
    invoices.purchaseRecords << buy;
    invoices.salesRecords << sell;
    if (EmbeddedArchive::taxpayer(invoices) != buy.buyerTaxId) return 19;
    invoices.salesRecords[0].sellerTaxId = sell.buyerTaxId;
    if (!EmbeddedArchive::taxpayer(invoices).isEmpty()) return 20;

    // Exercise the native equity example with the normal page and calculation
    // thread. The local preview stays offscreen instead of launching a browser.
    QTextBrowser preview;
    QDesktopServices::setUrlHandler("file", &preview, "setSource");
    SmartTaxWorkspace workspace;
    workspace.SetAuthorization(&auth);
    if (!workspace.OpenScenario("equity-structure")) return 8;
    auto* table = workspace.findChild<QTableWidget*>("smartTaxShareholders");
    auto* add = workspace.findChild<QPushButton*>("smartTaxAddShareholder");
    auto* confirm = workspace.findChild<QCheckBox*>("smartTaxOwnershipConfirmed");
    auto* calculate = workspace.findChild<QPushButton*>("primaryButton");
    if (!table || !add || !confirm || !calculate) return 9;
    for (int i = 0; i < 2 && table->rowCount() < 2; ++i) add->click();
    auto* first = qobject_cast<QLineEdit*>(table->cellWidget(0, 1));
    auto* second = qobject_cast<QLineEdit*>(table->cellWidget(1, 1));
    if (!first || !second) return 10;
    first->setText("60");
    second->setText("40");
    confirm->setChecked(true);
    calculate->click();
    QElapsedTimer wait;
    wait.start();
    while (workspace.ResultHtml().isEmpty() && wait.elapsed() < 20000) {
        QCoreApplication::processEvents(QEventLoop::AllEvents, 100);
        QThread::msleep(10);
    }
    QDesktopServices::unsetUrlHandler("file");
    if (workspace.ResultHtml().isEmpty()) return 17;
    if (QDir(config["archive_dir"].toString()).entryList({"*.json"}, QDir::Files).size() != 1) return 18;
    EmbeddedArchive::calculation(QStringLiteral("股权结构"), workspace.ResultHtml());

    QTimer::singleShot(30000, &app, [&]() { app.exit(11); });
    QTimer::singleShot(0, &app, [&]() {
        account.payroll.Request("status", {}, [&](const QJsonObject& reply, const QString& error) {
            if (!error.isEmpty() || !reply["canSend"].isBool()) { app.exit(12); return; }
            const QByteArray output = QByteArray("CHECK account=ok payroll_status=ok can_send=")
                    + (reply["canSend"].toBool() ? "true\n" : "false\n");
            DWORD written = 0;
            WriteFile(GetStdHandle(STD_OUTPUT_HANDLE), output.constData(), DWORD(output.size()), &written, nullptr);
            app.exit(0);
        });
    });
    const int code = app.exec();
    if (code) return code;
    account.apply(cloud); // Same-account renewal.
    if (!account.client.HasSession()) return 13;
    auto invalid = cloud;
    auto info = invalid["info"].toObject();
    const QString other = cloud["account_id"].toString() == "21" ? "22" : "21";
    info.insert("account_id", other);
    invalid.insert("account_id", other);
    invalid.insert("info", info);
    account.apply(invalid);
    if (account.client.HasSession()) return 14;
    account.apply(cloud);
    account.apply({});
    if (account.client.HasSession() || !auth.Allows("smart-tax")) return 15;
    invalid = cloud;
    invalid.insert("expires_at", 1);
    account.apply(invalid);
    return account.client.HasSession() ? 16 : 0;
}
