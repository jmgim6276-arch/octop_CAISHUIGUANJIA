// Windows-only embedded entry. No standalone updater, login or credential storage.
#include "archive.h"
#include "cloud.h"
#include "embeddedviewport.h"
#include "manageractions.h"
#include "customerpromptstyle.h"
#include <QMessageBox>
#include <QPlainTextEdit>
#include <QProcess>
#include <QLocale>
#include "mainwindow.h"
#include "businessanalysiscontroller.h"
#include "analysisworkspace.h"
#include "businessanalysisadapter.h"
#include "desktopbuttontranslator.h"
#include "desktopdisplaypolicy.h"
#include "integratedwordrenderer.h"
#include "caishui-version.h"
#include "startupappearance.h"
#include "pdf-parser/extractor.h"
#include <QApplication>
#include <QDialog>
#include <QFile>
#include <QFont>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QListWidget>
#include <QSettings>
#include <QTimer>
#include <QWindow>
#include <cstring>
#include <memory>
#include <windows.h>

namespace {
void cloudFailure(bool expired) {
    const QByteArray line = expired ? "CLOUD_ERROR expired\n" : "CLOUD_ERROR rejected\n";
    DWORD sent = 0;
    WriteFile(GetStdHandle(STD_OUTPUT_HANDLE), line.constData(), DWORD(line.size()), &sent, nullptr);
}

bool validHost(HWND host, DWORD pid) {
    DWORD actual = 0;
    return host && pid && GetWindowThreadProcessId(host, &actual) &&
           actual == pid && GetAncestor(host, GA_ROOT) == host;
}

bool readPipe(HANDLE pipe, QByteArray& buffer) {
    DWORD available = 0, count = 0;
    if (!PeekNamedPipe(pipe, nullptr, 0, nullptr, &available, nullptr) ||
        available + buffer.size() > 65536) return false;
    if (available) {
        char part[4096];
        if (!ReadFile(pipe, part, qMin<DWORD>(available, sizeof(part)), &count, nullptr)) return false;
        buffer.append(part, int(count));
    }
    return true;
}

QJsonObject takeMessage(QByteArray& buffer) {
    const int end = buffer.indexOf('\n');
    if (end < 0) return {};
    const QByteArray line = buffer.left(end);
    buffer.remove(0, end + 1);
    return QJsonDocument::fromJson(line).object();
}

bool place(HWND parent, HWND child, const QJsonObject& message, EmbeddedViewport& dialogs) {
    RECT rect = {};
    if (!GetClientRect(parent, &rect) || GetParent(child) != parent) return false;
    if (IsIconic(parent) || rect.bottom <= 0 || rect.right <= 0) return true;
    // CSS coordinates are normalized to the WebView viewport, not screen pixels.
    const auto box = message["bounds"].toArray();
    if (box.size() != 4) return false;
    for (auto n : box) if (!n.isDouble() || n.toDouble() < 0 || n.toDouble() > 1) return false;
    const int left = qRound(box.at(0).toDouble() * rect.right);
    const int top = qRound(box.at(1).toDouble() * rect.bottom);
    const int width = qRound(box.at(2).toDouble() * rect.right) - left;
    const int height = qRound(box.at(3).toDouble() * rect.bottom) - top;
    if (width < 1 || height < 1) return false;
    if (!SetWindowPos(child, HWND_TOP, left, top, width, height, SWP_NOACTIVATE)) return false;
    dialogs.resize();
    return true;
}

// Rebuild only on a pristine surface or after the user explicitly saves work
// and confirms. The same host, lease, customer, account and archive are kept.
class Surface final : public QObject {
public:
    MainWindow window;
    BusinessAnalysisController controller;
    EmbeddedViewport dialogs;
    HWND child;
    bool touched = false;

    Surface(WorkAuthorization& auth, EmbeddedAccount& account, QWindow* parent)
        : window(nullptr, &auth, false, false),
          controller(&window, CreateBusinessAnalysisAdapter()), dialogs(window) {
        window.SetAccountClient(&account.client,
            auth.Allows("purchase-sales-invoices") ? &account.payroll : nullptr);
        installManagerActions(window, account.client);
        window.setWindowFlags(Qt::Window | Qt::FramelessWindowHint);
        window.setAttribute(Qt::WA_ShowWithoutActivating);
        window.setMinimumSize(0, 0);
        child = HWND(window.winId());
        window.windowHandle()->setParent(parent);
        qApp->installEventFilter(this);
    }
    bool eventFilter(QObject*, QEvent* event) override {
        switch (event->type()) {
        case QEvent::MouseButtonPress:
        case QEvent::KeyPress:
        case QEvent::TouchBegin:
        case QEvent::InputMethod:
        case QEvent::Drop:
            touched = true;
            break;
        default: break;
        }
        return false;
    }
    bool placeIn(HWND host, const QJsonObject& message) {
        if (!place(host, child, message, dialogs)) return false;
        if (window.isVisible()) return true;
        window.show();
        return place(host, child, message, dialogs);
    }
    bool busy() const {
        if (QApplication::activeModalWidget() || QApplication::activePopupWidget()) return true;
        for (auto* page : window.findChildren<AnalysisWorkspace*>())
            if (page->EmbeddedBusy()) return true;
        for (auto* dialog : window.findChildren<QDialog*>())
            if (dialog->isVisible()) return true;
        for (auto* process : window.findChildren<QProcess*>())
            if (process->state() != QProcess::NotRunning) return true;
        for (auto* thread : window.findChildren<QThread*>())
            if (thread->isRunning()) return true;
        return false;
    }
};
}

int main(int argc, char* argv[]) {
    if (argc == 2 && !std::strcmp(argv[1], "--invoice-text-batch")) {
        QCoreApplication worker(argc, argv);
        return ReadInvoicePdfStream(true);
    }
    if (IntegratedWordRenderer::IsWorker(argc, argv)) {
        QCoreApplication worker(argc, argv);
        return IntegratedWordRenderer::RunWorker();
    }
    if (argc != 1) return 2;
    const HANDLE pipe = GetStdHandle(STD_INPUT_HANDLE);
    if (GetFileType(pipe) != FILE_TYPE_PIPE) return 3;
    QByteArray buffer;
    for (int i = 0; !buffer.contains('\n') && i < 500; ++i) {
        if (!readPipe(pipe, buffer)) return 4;
        if (!buffer.contains('\n')) Sleep(10);
    }
    auto initial = takeMessage(buffer);
    const HWND host = HWND(quintptr(initial["host"].toString().toULongLong()));
    const DWORD pid = initial["pid"].toInt();
    const QString profile = initial["profile"].toString();
    if (!validHost(host, pid) || profile.isEmpty() || profile.toLongLong() <= 0 ||
        profile != QString::number(profile.toLongLong())) return 5;

    DesktopDisplayPolicy::Initialize();
    if (!QLocale::system().uiLanguages().value(0).startsWith("zh", Qt::CaseInsensitive))
        QCoreApplication::setAttribute(Qt::AA_DontUseNativeDialogs);
    QApplication app(argc, argv);
    DesktopButtonTranslator translator;
    app.installTranslator(&translator);
    DesktopDisplayPolicy::AfterApplication();
    DesktopDisplayPolicy::MonitorChanges monitor(&app);
    CustomerPromptStyle::Policy promptStyle(&app);
    app.setApplicationName("TaxAdvisor-" + profile);
    app.setApplicationDisplayName(QStringLiteral("税参谋2.0"));
    app.setOrganizationName("KXCZ");
    app.setApplicationVersion(QString::fromLatin1(CAISHUI_VERSION));
    app.setQuitOnLastWindowClosed(false);
    app.setStyle("Fusion");
    app.setFont(QFont(QStringLiteral("Microsoft YaHei UI"), 10));
    app.setWindowIcon(StartupAppearance::WindowIcon());
    qRegisterMetaType<AnalysisParameters>("AnalysisParameters");
    QFile styles(":/styles/styles.qss");
    if (styles.open(QIODevice::ReadOnly | QIODevice::Text))
        app.setStyleSheet(QString::fromUtf8(styles.readAll()));

    std::unique_ptr<QWindow> parent(QWindow::fromWinId(WId(host)));
    if (!parent) return 6;
    WorkAuthorization auth;
    QSet<QString> modules;
    for (const auto entry : initial["modules"].toArray()) modules.insert(entry.toString());
    // Local work is scoped to the authenticated, continuously renewed host session.
    auth.Grant(modules, 15000);
    if (!auth.BeginSession()) return 7;
    const auto customer = initial["customer_id"].toString();
    const auto archiveDir = initial["archive_dir"].toString();
    if (!archiveDir.isEmpty() && !EmbeddedArchive::initialize(archiveDir, customer)) return 10;
    EmbeddedAccount account(&auth, customer);
    const bool initialCloud = !initial["cloud"].toObject().isEmpty();
    if (initialCloud) account.apply(initial.take("cloud").toObject());
    std::unique_ptr<Surface> view(new Surface(auth, account, parent.get()));
    if (GetParent(view->child) != host || !(GetWindowLongPtr(view->child, GWL_STYLE) & WS_CHILD)) return 8;
    account.workspace.deferRetirement = true;
    bool applyRequested = false, mounted = false;
    QObject::connect(&account.client, &AccountClient::WorkspaceContentCleared, &app, [&] {
        if (!view) return;
        view->window.setEnabled(false);
        for (auto* dialog : view->window.findChildren<QDialog*>())
            if (dialog->isVisible()) dialog->reject();
        view->window.hide();
    });
    QJsonObject lastPlace;
    QObject::connect(&account.client, &AccountClient::HostAction, &app, [&](const QString& action) {
        if (action != "account" && action != "updates" && action != "refresh" && action != "logout") return;
        if (!validHost(host, pid)) return;
        const auto line = QByteArray("HOST_ACTION ") + action.toLatin1() + '\n';
        DWORD sent = 0;
        if (WriteFile(GetStdHandle(STD_OUTPUT_HANDLE), line.constData(), DWORD(line.size()), &sent, nullptr)
            && sent == DWORD(line.size()) && action == "refresh") account.refreshing();
    });
    QObject::connect(&account.client, &AccountClient::ApplyWorkspaceContent, &app, [&] {
        if (!account.workspace.pending()) return;
        if (view->busy() || account.client.property("feedbackSending").toBool()) {
            QMessageBox::information(&view->window, QStringLiteral("应用新资料"),
                QStringLiteral("请先等待当前任务完成，关闭业务对话框后再应用。"));
            return;
        }
        applyRequested = QMessageBox::question(&view->window, QStringLiteral("应用新资料"),
            QStringLiteral("应用后将重新打开税参谋工作区，未保存的输入和结果会清空。确认已保存并继续？"),
            QMessageBox::Yes | QMessageBox::No, QMessageBox::No) == QMessageBox::Yes;
    });
    QElapsedTimer lease;
    lease.start();
    QTimer timer;
    QObject::connect(&timer, &QTimer::timeout, &app, [&]() {
        const bool connected = account.client.HasSession();
        account.checkExpiry();
        if (connected && !account.client.HasSession()) cloudFailure(true);
        bool alive = validHost(host, pid) && GetParent(view->child) == host && lease.elapsed() < 20000
                     && readPipe(pipe, buffer);
        while (alive && buffer.contains('\n')) {
            const QJsonObject msg = takeMessage(buffer);
            const auto op = msg["op"].toString();
            if (op == "hide") { mounted = false; view->window.hide(); }
            else if (op == "cloud") {
                const auto cloud = msg["cloud"].toObject();
                account.apply(cloud);
                if (!cloud.isEmpty() && !account.client.HasSession()) cloudFailure(false);
            }
            else if (op == "place") {
                lastPlace = msg;
                mounted = true;
                if (!account.workspace.retiring()) alive = view->placeIn(host, msg);
            } else if (op != "heartbeat") alive = false;
            lease.restart();
        }
        const bool retiring = account.workspace.retiring();
        const bool activate = account.workspace.pending() && (applyRequested || !view->touched);
        if (alive && (retiring || activate) && QThread::currentThread()->loopLevel() == 1 &&
            !view->busy() && !account.client.property("feedbackSending").toBool()) {
            if (!retiring && !account.workspace.validate()) { applyRequested = false; return; }
            const bool explicitRequest = applyRequested || retiring;
            auto* editor = view->window.findChild<QPlainTextEdit*>("accountFeedback");
            const QString draft = editor ? editor->toPlainText() : QString();
            const auto submission = editor ? editor->property("submissionId") : QVariant();
            // Join the old controller before changing the immutable catalog.
            view.reset();
            account.workspace.finishRetirement();
            if (activate) account.activateContent();
            view.reset(new Surface(auth, account, parent.get()));
            if (!draft.isEmpty()) {
                if (auto* restored = view->window.findChild<QPlainTextEdit*>("accountFeedback")) {
                    restored->setProperty("resumeSubmission", submission);
                    restored->setPlainText(draft);
                }
            }
            if (explicitRequest) {
                for (auto* button : view->window.findChildren<QPushButton*>("secondaryNavigation"))
                    if (button->text() == QStringLiteral("我的")) button->click();
            }
            view->touched = explicitRequest;
            alive = GetParent(view->child) == host && (!mounted || view->placeIn(host, lastPlace));
        }
        applyRequested = false;
        if (!alive) {
            timer.stop();
            auth.Deny();
            view->window.hide();
            app.quit();
        }
    });
    timer.start(30);
    const QByteArray receipt = "READY " + app.applicationVersion().toLatin1() + "\n";
    DWORD sent = 0;
    if (!WriteFile(GetStdHandle(STD_OUTPUT_HANDLE), receipt.constData(), DWORD(receipt.size()), &sent, nullptr))
        return 9;
    if (initialCloud && !account.client.HasSession()) cloudFailure(false);
    const int code = app.exec();
    view.reset();
    account.workspace.deferRetirement = false;
    account.clear();
    return code;
}
