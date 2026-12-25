// Standalone QA entry. Only synthetic sessions from the loopback test fixture.
#include "cloud.h"
#include "accountwidget.h"
#include "contentcatalog.h"
#include "librarycatalog.h"
#include <QApplication>
#include <QElapsedTimer>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QThread>
#include <windows.h>

namespace {
template<typename Predicate>
bool waitFor(Predicate condition, int limit = 10000)
{
    QElapsedTimer clock;
    clock.start();
    do {
        QCoreApplication::processEvents(QEventLoop::AllEvents, 50);
        if (condition()) return true;
        QThread::msleep(10);
    } while (clock.elapsed() < limit);
    return false;
}
}

int main(int argc, char** argv)
{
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
    const QUrl origin(cloud["origin"].toString(), QUrl::StrictMode);
    if (!AccountTransport::ValidOrigin(origin, true) || origin.scheme() != "http" ||
        origin.host() != "127.0.0.1" || origin.port() <= 0) return 3;
    QStandardPaths::setTestModeEnabled(true);
    QApplication app(argc, argv);
    app.setApplicationName("TaxAdvisor-WorkspaceQA");
    WorkAuthorization auth;
    auth.Grant({"smart-tax", "financial-statements", "purchase-sales-invoices",
                "tax-library", "contract-library"}, 15000);
    if (!auth.BeginSession()) return 4;
    EmbeddedAccount account(&auth, "qa");
    AccountWidget page(&account.client);
    auto* text = page.findChild<QPlainTextEdit*>("accountFeedback");
    auto* send = page.findChild<QPushButton*>("accountPrimary");
    auto* count = page.findChild<QLabel*>("accountCounter");
    auto* result = page.findChild<QLabel*>("accountFeedbackResult");
    if (!text || !send || !count || !result) return 5;

    auto payrollOnly = cloud;
    payrollOnly.remove("workspace");
    account.apply(payrollOnly);
    const QString draft = QStringLiteral("合成反馈");
    text->setPlainText(draft);
    if (!account.client.HasSession() || text->isReadOnly() || send->isEnabled()) return 6;
    send->click();
    if (text->toPlainText() != draft || !ContentCatalog::Current().entries.isEmpty()) return 7;
    account.apply(cloud);
    if (text->toPlainText() != draft || !send->isEnabled()) return 8;
    // The fixture delays the manifest. No synchronous wait or partial catalog.
    if (account.activateContent() || !ContentCatalog::Current().entries.isEmpty()) return 9;
    if (config["reject_content"].toBool()) {
        if (waitFor([&] {
                return account.activateContent() || !ContentCatalog::Current().entries.isEmpty();
            }, 2500)) return 10;
        account.clear();
        return ContentCatalog::Current().entries.isEmpty() ? 0 : 11;
    }
    if (!waitFor([&] { return account.activateContent(); })) return 12;
    if (config["linked"].toBool()) {
        // Synthetic Django test only. The process is already restricted to
        // loopback and to a short-lived manager session from the test fixture.
        if (ContentCatalog::Current().entries.size() != 3 ||
            ContentCatalog::Document("support-config")["contactText"].toString().isEmpty() ||
            ContentCatalog::Document("industry-vat").isEmpty()) return 61;
        LibraryCatalog library;
        if (!library.Load()) return 62;
        const auto* extra = library.Find("published-qa-contract");
        if (!extra || !library.IsAvailable(*extra)) return 63;
        bool received = false, accepted = false;
        QObject::connect(&account.client, &AccountClient::FeedbackFinished, &page,
                         [&](bool ok, const QString&) { received = true; accepted = ok; });
        send->click();
        if (!waitFor([&] { return received; }) || !accepted || !text->toPlainText().isEmpty()) return 64;
        account.clear();
        return ContentCatalog::Current().entries.isEmpty() && !send->isEnabled() ? 0 : 65;
    }
    if (ContentCatalog::Current().entries.size() != 1 ||
        ContentCatalog::Document("support-config").value("contactText").toString() != "QA contact A")
        return 13;

    bool answered = false, statusOk = false;
    account.payroll.Request("status", {}, [&](const QJsonObject& reply, const QString& error) {
        answered = true;
        statusOk = error.isEmpty() && reply["canSend"].isBool() && !reply["canSend"].toBool();
    });
    if (!waitFor([&] { return answered; }) || !statusOk) return 14;

    text->setPlainText(QStringLiteral("   "));
    if (send->isEnabled()) return 15;
    text->setPlainText(QStringLiteral("测"));
    if (!send->isEnabled()) return 16;
    // 199 Chinese characters and one supplementary-plane Unicode character.
    const QString exact = QString(199, QChar(0x6d4b)) + QString::fromUtf8("\xf0\x9f\x92\xa1");
    text->setPlainText(exact + "X");
    if (send->isEnabled() || !count->text().contains("201")) return 17;
    send->click();
    text->setPlainText(exact);
    if (!send->isEnabled() || !count->text().contains("200")) return 18;
    int responses = 0;
    bool accepted = false;
    QObject::connect(&account.client, &AccountClient::FeedbackFinished, &page,
                     [&](bool success, const QString&) { ++responses; accepted = success; });
    // Only the fifth reply is a valid 201 with the expected code and UUID.
    for (int i = 1; i <= 5; ++i) {
        send->click();
        if (!waitFor([&] { return responses >= i; }) || responses != i) return 20 + i;
        if (accepted != (i == 5) || result->text().trimmed().isEmpty()) return 30 + i;
        if (i < 5 && (!send->isEnabled() || text->toPlainText() != exact)) return 40 + i;
    }
    if (!text->toPlainText().isEmpty() || send->isEnabled()) return 50;
    account.clear();
    if (!ContentCatalog::Current().entries.isEmpty() || account.client.HasSession() ||
        !auth.Allows("smart-tax")) return 51;
    text->setPlainText(draft);
    if (send->isEnabled() || text->toPlainText() != draft) return 52;
    return 0;
}
