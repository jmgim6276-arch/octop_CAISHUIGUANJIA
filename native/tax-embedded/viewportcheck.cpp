// Separate, synthetic QA target. Never included by the embedded application.
#include "embeddedviewport.h"
#include "adaptivewindow.h"
#include "cloud.h"
#include "templatecheck.h"
#include "pagecheck.h"
#include "manageractions.h"
#include "customerpromptstyle.h"
#include "desktopbuttontranslator.h"
#include "caishui-version.h"
#include <QFileDialog>
#include <QDialogButtonBox>
#include "desktopdisplaypolicy.h"
#include "smarttaxworkspace.h"
#include "dialogs/socialcontributiondialog.h"
#include "dialogs/taxparameterdialog.h"
#include <QApplication>
#include <QAbstractButton>
#include <QDir>
#include <QFile>
#include <QListWidget>
#include <QLineEdit>
#include <QPushButton>
#include <QScrollBar>
#include <QStandardPaths>
#include <QTabWidget>
#include <QThread>
#include <QWindow>
#include <cstdio>
#include <memory>

namespace {
int failures = 0;
void expect(bool pass, const char* item) {
    if (!pass) {
        std::fprintf(stdout, "FAIL %s\n", item);
        ++failures;
    }
}
void settle() {
    for (int i = 0; i < 5; ++i) {
        QCoreApplication::processEvents(QEventLoop::AllEvents, 50);
        QThread::msleep(4);
    }
}
bool visibleToHost(QWidget* widget) {
    const QPoint center = widget->rect().center();
    if (widget->width() <= 0 || widget->height() <= 0 || !widget->isVisible()) return false;
    for (auto* parent = widget->parentWidget(); parent; parent = parent->parentWidget()) {
        if (!parent->rect().contains(widget->mapTo(parent,center))) return false;
        if (parent->isWindow()) break;
    }
    auto* top = widget->window();
    auto* found = top->childAt(widget->mapTo(top,center));
    return found && (found == widget || widget->isAncestorOf(found));
}
void reveal(QWidget* widget) {
    for (auto* p = widget->parentWidget(); p; p = p->parentWidget()) {
        if (auto* area = qobject_cast<QScrollArea*>(p)) {
            if (area->widget() && area->widget()->isAncestorOf(widget))
                area->ensureWidgetVisible(widget, 4, 4);
        }
        if (p->isWindow()) break;
    }
    QCoreApplication::processEvents();
}
int audit(QWidget* surface, const QString& name) {
    int checked=0, hidden=0;
    for (auto* b : surface->findChildren<QPushButton*>()) {
        if (b->window() != surface || !b->isVisible() || b->text().isEmpty()) continue;
        ++checked;
        reveal(b);
        if ((name == "contract-library" && b->objectName() == "primaryButton") ||
            b->objectName() == "socialLookup")
            expect(singleLineFits(b), "Chinese button caption fits");
        // Measure the actual glyphs. Line spacing exceeds the ink bounds
        // of the single-line link and close icon in the original social table.
        if (visibleToHost(b) && b->height() >= b->fontMetrics().tightBoundingRect(b->text()).height()) continue;
        ++hidden;
        auto pos=b->mapTo(surface,b->rect().center());
        if (hidden<=4) std::printf("miss %s %s %s pos=%d,%d\n", qPrintable(name),qPrintable(b->objectName()),
            qPrintable(b->text().left(18)),pos.x(),pos.y());
    }
    std::printf("audit %s size=%dx%d min=%dx%d actions=%d missed=%d\n",qPrintable(name),
        surface->width(),surface->height(),surface->minimumSizeHint().width(),surface->minimumSizeHint().height(),checked,hidden);
    return hidden;
}
void capture(QWidget* surface, const QString& id) {
    if (!qEnvironmentVariableIsEmpty("TAX_VIEWPORT_CAPTURE"))
        surface->grab().save(id+".png");
}
}

int main(int argc, char** argv) {
    std::setvbuf(stdout, nullptr, _IONBF, 0);
    auto native = NativeDisplayProbe::Read();
    const int dpi = qEnvironmentVariableIntValue("TAX_VIEWPORT_TEST_DPI");
    if (dpi > 0)
        for (auto& monitor : native.monitors) monitor.effectiveDpi = dpi;
    DesktopDisplayPolicy::Initialize(native);
    QStandardPaths::setTestModeEnabled(true);
    QCoreApplication::setAttribute(Qt::AA_DontUseNativeDialogs);
    QApplication app(argc,argv);
    DesktopButtonTranslator translator;
    app.installTranslator(&translator);
    CustomerPromptStyle::Policy promptStyle(&app);
    app.setApplicationVersion(QString::fromLatin1(CAISHUI_VERSION));
    DesktopDisplayPolicy::AfterApplication();
    app.setApplicationName("TaxAdvisor-ViewportQA");
    app.setQuitOnLastWindowClosed(false);
    app.setStyle("Fusion");
    app.setFont(QFont(QStringLiteral("Microsoft YaHei UI"),10));
    QFile styles(":/styles/styles.qss");
    if (!styles.open(QIODevice::ReadOnly)) return 2;
    app.setStyleSheet(QString::fromUtf8(styles.readAll()));
    HWND host = CreateWindowExW(WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW, L"STATIC", L"QA", WS_POPUP,
                               -12000,-12000,2600,1800,nullptr,nullptr,nullptr,nullptr);
    if (!host) return 3;
    ShowWindow(host, SW_SHOWNOACTIVATE);
    {
        std::unique_ptr<QWindow> parent(QWindow::fromWinId(WId(host)));
        WorkAuthorization auth;
        auth.Grant({"smart-tax","financial-statements","purchase-sales-invoices","tax-library","contract-library"},15000);
        if (!auth.BeginSession()) return 4;
        EmbeddedAccount account(&auth, "QA");
        MainWindow window(nullptr,&auth,false,true);
        window.SetAccountClient(&account.client,&account.payroll);
        installManagerActions(window, account.client);
        EmbeddedViewport dialogs(window);
        window.setWindowFlags(Qt::Window | Qt::FramelessWindowHint);
        window.setAttribute(Qt::WA_ShowWithoutActivating);
        window.setMinimumSize(0,0);
        const HWND child=HWND(window.winId());
        window.windowHandle()->setParent(parent.get());
        window.show();
        auto resize=[&](int width,int height) {
            SetWindowPos(child,HWND_TOP,0,0,width,height,SWP_NOACTIVATE);
            dialogs.resize();
            settle();
            std::printf("resize=%dx%d actual=%dx%d dpr=%.2f\n",width,height,
                window.width(),window.height(),double(window.devicePixelRatioF()));
        };
        resize(740,390);
        auto* list=window.findChild<QListWidget*>("moduleList");
        auto* stack=window.findChild<QStackedWidget*>("workspaceStack");
        if (!list || list->count()!=5 || !stack) return 5;
        auto* accountPage = window.findChild<QWidget*>("accountWorkspace");
        auto* landingPage = stack->currentWidget();
        expect(accountPage && accountPage->isVisible() && landingPage && landingPage->isAncestorOf(accountPage),
               "desktop login starts in My Account");
        std::printf("landing account=%d row=%d\n", int(accountPage && accountPage->isVisible()), list->currentRow());
        const auto resizeLogical = [&](int w, int h) {
            resize(qRound(w * window.devicePixelRatioF()), qRound(h * window.devicePixelRatioF()));
        };
        const auto expectSize = [&](const char* phase, qreal expected) {
            const qreal actual = window.property("windowReadabilityFactor").toDouble();
            std::printf("reading %s client=%dx%d factor=%.2f expected=%.2f icon=%d\n",
                        phase, window.contentsRect().width(), window.contentsRect().height(),
                        double(actual), double(expected), list->iconSize().width());
            expect(qFuzzyCompare(actual,expected) && !window.isMaximized(), "match desktop readable scale");
            expect(list->iconSize().width() == qRound(24 * expected), "desktop navigation icon scale");
        };
        // Use only the isolated off-screen QA host. The Win32 style toggles
        // independently of the child's geometry, as it can do in a WebView.
        const auto setHostMaximized = [&](bool value) {
            const LONG_PTR flags = GetWindowLongPtr(host,GWL_STYLE);
            SetWindowLongPtr(host,GWL_STYLE,value ? flags | WS_MAXIMIZE : flags & ~WS_MAXIMIZE);
            expect(bool(IsZoomed(host)) == value, "simulated host state");
            dialogs.syncHostState(host);
            settle();
        };
        resizeLogical(1248,828);
        auto* search=window.findChild<QLineEdit*>("workspaceSearch");
        if (!search) return 7;
        const int searchOrigin=search->x();
        capture(&window,"landing-account");
        resizeLogical(1600,1000);
        expectSize("normal",1.0);

        setHostMaximized(true);
        expectSize("maximized",1.2);
        resizeLogical(1120,700);
        expectSize("constrained",1.0);
        resizeLogical(1600,1000);
        expectSize("expanded",1.2);
        setHostMaximized(false);
        expectSize("restored",1.0);
        resizeLogical(1248,828);
        std::printf("reading search before=%d restored=%d\n",searchOrigin,search->x());
        expect(searchOrigin==search->x(),"restore desktop search position");
        capture(&window,"desktop-account");
        expect(stack->currentWidget()==landingPage, "host resize retains starting page");
        for (int i=0; i<list->count(); ++i) {
            const auto key=list->item(i)->data(Qt::UserRole).toString();
            list->setCurrentRow(i);
            settle();
            capture(&window,"desktop-"+key);
        }
        for (auto* button : window.findChildren<QPushButton*>("secondaryNavigation")) {
            if (button->text()!=QStringLiteral("报告中心")) continue;
            button->click();
            settle();
            capture(&window,"desktop-report-center");
        }
        list->setCurrentRow(1);
        settle();
        auto* retained = stack->currentWidget();
        window.hide();
        settle();
        window.show();
        settle();
        expect(retained && retained!=landingPage && stack->currentWidget()==retained && list->currentRow()==1,
               "returning to host preserves active page");
        resize(740,390);
        for (int i=0; i<list->count(); ++i) {
            const auto key=list->item(i)->data(Qt::UserRole).toString();
            list->setCurrentRow(i);
            settle();
            expect(stack->currentWidget() && stack->currentWidget()->isVisible(), "module");
            expect(audit(&window,key)==0, "module actions reachable");
            capture(&window,key);
        }
        expect(checkTemplates(window, auth), "contract template workflow");
        for (auto* b : window.findChildren<QPushButton*>("secondaryNavigation")) {
            reveal(b);
            expect(visibleToHost(b),"navigation");
            b->click();
            settle();
            expect(audit(&window,b->text())==0,"secondary actions reachable");
        }
        auto* editor=window.findChild<QPlainTextEdit*>("accountFeedback");
        auto* copy=window.findChild<QPushButton*>("copyVersionInformation");
        auto* version=window.findChild<QLabel*>("programUpdateStatus");
        expect(editor && editor->isVisible() && copy && copy->isVisible() && version
               && version->text() == QStringLiteral("当前版本 2.0")
               && version->toolTip().contains("2.0.0.1220"), "account editor and embedded version");
        QSet<QString> actions;
        QObject::connect(&account.client,&AccountClient::HostAction,&window,
                         [&](const QString& key) { actions.insert(key); });
        for (auto* b : window.findChildren<QPushButton*>()) {
            if (!b->isVisible() || !b->isEnabled()) continue;
            const QStringList hostLabels{QStringLiteral("管家账号"), QStringLiteral("刷新账号状态"),
                                         QStringLiteral("退出财税管家"), QStringLiteral("检查更新")};
            if (hostLabels.contains(b->text())) b->click();
        }
        expect(actions == QSet<QString>{"account","refresh","logout","updates"} && auth.Allows("smart-tax"),
               "host routes do not perform independent login or logout");
        resize(1900,1300);
        if (editor) reveal(editor);
        capture(&window,"account");
        std::printf("audit page account actions=%d\n", actions.size());
        for (bool save : {false,true}) {
            QFileDialog picker(&window,save ? QStringLiteral("另存为") : QStringLiteral("打开"));
            picker.setOption(QFileDialog::DontUseNativeDialog);
            picker.setAcceptMode(save ? QFileDialog::AcceptSave : QFileDialog::AcceptOpen);
            picker.setDirectory(QDir::currentPath());
            picker.setAttribute(Qt::WA_ShowWithoutActivating);
            picker.show();
            settle();
            const QString id=save?"save-picker":"open-picker";
            capture(&picker,id);
            QStringList captions;
            for(auto* button : picker.findChildren<QPushButton*>())
                if(button->isVisible())captions<<button->text().remove('&');
            std::printf("audit page %s actions=%s\n",qPrintable(id),qPrintable(captions.join(",")));
            expect(captions.contains(QStringLiteral("取消")) &&
                   captions.contains(save?QStringLiteral("保存"):QStringLiteral("打开")), "Chinese file dialog");
            picker.reject();
        }
        list->setCurrentRow(0);
        settle();
        auto* smart=window.findChild<SmartTaxWorkspace*>();
        if (!smart) return 6;
        for (const auto& k : QStringList{"qgzch","qlwbc","qgth","qkpjs"}) {
            resize(1120,760);
            smart->CalculatorDialogRequested(k);
            settle();
            QDialog* dlg=nullptr;
            for (auto* d:window.findChildren<QDialog*>(QString(),Qt::FindDirectChildrenOnly))
                if (d->isVisible()) dlg=d;
            if (!dlg) return 7;
            capture(dlg,k+"-open");
            const HWND handle=HWND(dlg->winId());
            expect(GetParent(handle)==child, "calculator is embedded");
            auto bounds = [&] {
                RECT frame={}, client={};
                GetWindowRect(handle,&frame);
                GetClientRect(child,&client);
                MapWindowPoints(child,nullptr,reinterpret_cast<POINT*>(&client),2);
                bool contained = frame.left>=client.left && frame.right<=client.right &&
                                 frame.top>=client.top && frame.bottom<=client.bottom;
                std::printf("fit %s delta=%ld,%ld,%ld,%ld\n",qPrintable(k),frame.left-client.left,
                            frame.top-client.top,frame.right-client.right,frame.bottom-client.bottom);
                expect(contained,"contained by native parent");
            };
            bounds();
            expect(audit(dlg,k+"-wide")==0, "wide calculator actions");
            resize(620,320);
            bounds();
            capture(dlg,k);
            auto* tabs=dlg->findChild<QTabWidget*>();
            for (int i=0; i<(tabs?tabs->count():1); ++i) {
                if (tabs) tabs->setCurrentIndex(i);
                settle();
                expect(audit(dlg,k+QString::number(i))==0,"calculator controls reachable");
            }
            capture(dlg,k+"-end");
            resize(1640,1080);
            bounds();
            expect(GetParent(handle)==child, "still embedded after resize");
            dlg->close();
            settle();
            expect(!dlg->isVisible(),"close");
            resize(620,320);
            smart->CalculatorDialogRequested(k);
            settle();
            bounds();
            expect(dlg->isVisible(),"reopen");
            dlg->close();
            settle();
        }
        resize(660,360);
        SocialContributionRules initial;
        SocialContributionDialog social(initial,&window);
        TaxParameterDialog parameters(&window);
        for (auto* dlg : QList<QDialog*>{&social,&parameters}) {
            dlg->setAttribute(Qt::WA_ShowWithoutActivating);
            dlg->show();
            settle();
            auto id=QString::fromLatin1(dlg->metaObject()->className());
            capture(dlg,id);
            expect(audit(dlg,id)==0, "dialog controls reachable");
            const QRect area=AdaptiveWindow::AvailableClient(dlg);
            std::printf("dialog %s area=%dx%d initial=%dx%d\n",qPrintable(id),area.width(),area.height(),dlg->width(),dlg->height());
            expect(dlg->width()<=area.width() && dlg->height()<=area.height(), "fits desktop");
            dlg->resize(area.width()+120,area.height()+60);
            settle();
            expect(dlg->width()<=area.width() && dlg->height()<=area.height(), "refit oversized dialog");
            expect(audit(dlg,id)==0, "oversized controls reachable");
            dlg->reject();
        }
        if (qEnvironmentVariableIntValue("TAX_VIEWPORT_TEST_DPI") == 144 ||
            qEnvironmentVariableIntValue("TAX_VIEWPORT_TEST_DPI") == 0) {
            resize(2120,1400);
            expect(checkNativePages(window), "all native pages");
        }
        app.removeEventFilter(&dialogs);
        window.hide();
    }
    DestroyWindow(host);
    std::printf("failures=%d\n",failures);
    return failures?1:0;
}
