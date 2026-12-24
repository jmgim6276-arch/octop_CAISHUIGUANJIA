// Windows-only embedded entry. No standalone updater, login or credential storage.
#include "archive.h"
#include "cloud.h"
#include "mainwindow.h"
#include "businessanalysiscontroller.h"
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

// Older calculator pages are modeless QDialogs. Keep their close controls and
// contain their native surfaces within the workspace, even when it is resized.
class Calculators final : public QObject {
    MainWindow& root;
public:
    explicit Calculators(MainWindow& window) : root(window) {}
    bool eventFilter(QObject* obj, QEvent* event) override {
        if (event->type() != QEvent::Show) return false;
        auto* dialog = qobject_cast<QDialog*>(obj);
        if (!dialog || dialog->isModal() || !dialog->isWindow() ||
            dialog->parentWidget() != &root) return false;
        const QByteArray type(dialog->metaObject()->className());
        if (type != "QGZCHDlg" && type != "QLWBCDlg" && type != "QGTHDlg" && type != "QKPJSDlg")
            return false;
        dialog->winId();
        dialog->windowHandle()->setParent(root.windowHandle());
        fit(dialog);
        return false;
    }
    void fit(QDialog* dialog) {
        const HWND h = HWND(dialog->winId());
        RECT rect = {};
        GetClientRect(HWND(root.winId()), &rect);
        LONG_PTR style = GetWindowLongPtr(h, GWL_STYLE);
        SetWindowLongPtr(h, GWL_STYLE, (style & ~(WS_POPUP | WS_MAXIMIZEBOX | WS_MINIMIZEBOX))
                          | WS_CHILD | WS_CAPTION | WS_SYSMENU);
        SetWindowPos(h, HWND_TOP, 0, 0, rect.right, rect.bottom, SWP_NOACTIVATE | SWP_FRAMECHANGED);
    }
    void resize() {
        for (QDialog* dialog : root.findChildren<QDialog*>(QString(), Qt::FindDirectChildrenOnly))
            if (dialog->isVisible() && dialog->windowHandle() &&
                dialog->windowHandle()->parent() == root.windowHandle()) fit(dialog);
    }
};

bool place(HWND parent, HWND child, const QJsonObject& message, Calculators& dialogs) {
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
    QApplication app(argc, argv);
    DesktopButtonTranslator translator;
    app.installTranslator(&translator);
    DesktopDisplayPolicy::AfterApplication();
    DesktopDisplayPolicy::MonitorChanges monitor(&app);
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
    MainWindow window(nullptr, &auth, false, false);
    window.SetAccountClient(&account.client,
        auth.Allows("purchase-sales-invoices") ? &account.payroll : nullptr);
    BusinessAnalysisController controller(&window, CreateBusinessAnalysisAdapter());
    Calculators dialogs(window);
    app.installEventFilter(&dialogs);
    window.setWindowFlags(Qt::Window | Qt::FramelessWindowHint);
    window.setAttribute(Qt::WA_ShowWithoutActivating);
    window.setMinimumSize(0, 0);
    const HWND child = HWND(window.winId());
    window.windowHandle()->setParent(parent.get());
    if (GetParent(child) != host || !(GetWindowLongPtr(child, GWL_STYLE) & WS_CHILD)) return 8;
    QElapsedTimer lease;
    lease.start();
    QTimer timer;
    QObject::connect(&timer, &QTimer::timeout, &app, [&]() {
        const bool connected = account.client.HasSession();
        account.checkExpiry();
        if (connected && !account.client.HasSession()) cloudFailure(true);
        bool alive = validHost(host, pid) && GetParent(child) == host && lease.elapsed() < 20000
                     && readPipe(pipe, buffer);
        while (alive && buffer.contains('\n')) {
            const QJsonObject msg = takeMessage(buffer);
            const auto op = msg["op"].toString();
            if (op == "hide") window.hide();
            else if (op == "cloud") {
                const auto cloud = msg["cloud"].toObject();
                account.apply(cloud);
                if (!cloud.isEmpty() && !account.client.HasSession()) cloudFailure(false);
            }
            else if (op == "place") {
                alive = place(host, child, msg, dialogs);
                if (alive && !window.isVisible()) {
                    window.show();
                    alive = place(host, child, msg, dialogs);
                }
            } else if (op != "heartbeat") alive = false;
            lease.restart();
        }
        if (!alive) {
            timer.stop();
            auth.Deny();
            account.clear();
            window.hide();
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
    app.removeEventFilter(&dialogs);
    return code;
}
