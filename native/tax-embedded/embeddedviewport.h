#pragma once
#include "adaptivewindow.h"
#include "mainwindow.h"
#include <QApplication>
#include <QDialog>
#include <QPointer>
#include <QWindow>
#include <qt_windows.h>

// Older calculator pages are modeless QDialogs. Keep their close controls and
// contain their native surfaces within the workspace, even when it is resized.
class EmbeddedViewport final : public AdaptiveWindow::Policy {
    MainWindow& root;
public:
    explicit EmbeddedViewport(MainWindow& window)
        : AdaptiveWindow::Policy(qApp, [this](QWidget* w) {
              // The host positions native children even when the work area changes.
              return w == &root || calculator(w) ? w->geometry() : AdaptiveWindow::AvailableClient(w);
          }), root(window) {}

    void syncHostState(HWND parent) {
        // A WebView can be nested several levels below the manager frame.
        // Only the frame carries WS_MAXIMIZE. Never maximize the child itself.
        const HWND frame = GetAncestor(parent, GA_ROOT);
        if (!frame || IsIconic(frame)) return;
        const bool zoomed = IsZoomed(frame) != FALSE;
        if (root.property("embeddedHostMaximized").toBool() != zoomed)
            root.setProperty("embeddedHostMaximized", zoomed);
    }

    void resize() {
        for (auto* dialog : root.findChildren<QDialog*>(QString(), Qt::FindDirectChildrenOnly))
            if (dialog->isVisible() && dialog->windowHandle() &&
                dialog->windowHandle()->parent() == root.windowHandle()) fit(dialog);
    }

private:
    QDialog* calculator(QObject* obj) const {
        auto* dialog = qobject_cast<QDialog*>(obj);
        if (!dialog || dialog->isModal() || !dialog->isWindow() ||
            dialog->parentWidget() != &root) return nullptr;
        const QByteArray type(dialog->metaObject()->className());
        return type == "QGZCHDlg" || type == "QLWBCDlg" || type == "QGTHDlg" || type == "QKPJSDlg"
                   ? dialog : nullptr;
    }

    bool eventFilter(QObject* obj, QEvent* event) override {
        if (obj == &root) return false;
        auto* dialog = calculator(obj);
        if (!dialog) return AdaptiveWindow::Policy::eventFilter(obj, event);
        if (event->type() != QEvent::Show) return false;
        if (!dialog->findChild<QScrollArea*>("calculatorViewport", Qt::FindDirectChildrenOnly)) {
            // The tabbed forms report too small a minimum size. Use
            // the initial designer canvas, before the first native resize.
            auto* body = new QWidget;
            body->setMinimumSize(dialog->size().expandedTo(dialog->minimumSizeHint()));
            body->setLayout(dialog->layout());
            auto* layout = new QVBoxLayout(dialog);
            layout->setContentsMargins(0, 0, 0, 0);
            layout->addWidget(AdaptiveWindow::Viewport(body, dialog, "calculatorViewport"));
            dialog->setMinimumSize(0, 0);
        }
        dialog->winId();
        dialog->windowHandle()->setParent(root.windowHandle());
        fit(dialog);
        // Qt can apply its saved dialog geometry after the Show event.
        QPointer<QDialog> pending(dialog);
        QTimer::singleShot(0, this, [this, pending] {
            if (pending && pending->isVisible()) fit(pending);
        });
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
};
