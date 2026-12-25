#pragma once
#include "accountclient.h"
#include "mainwindow.h"
#include <QApplication>
#include <QClipboard>
#include <QLabel>
#include <QPushButton>
#include <QStatusBar>

// The original status-bar actions are still available. Installation and
// account changes are owned by the authenticated manager shell.
inline void installManagerActions(MainWindow& window, AccountClient& client) {
    auto* bar = window.statusBar();
    bar->setSizeGripEnabled(false);
    const auto number = QCoreApplication::applicationVersion();
    auto* version = new QLabel(QStringLiteral("当前版本 ") + number.section('.', 0, 1), bar);
    version->setObjectName("programUpdateStatus");
    version->setToolTip(QStringLiteral("税参谋 ") + number);
    version->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Preferred);
    bar->addWidget(version, 1);
    auto* check = new QPushButton(QStringLiteral("检查更新"), bar);
    check->setObjectName("checkForUpdates");
    check->setToolTip(QStringLiteral("打开财税管家的版本更新"));
    check->setAccessibleName(QStringLiteral("检查财税管家更新"));
    bar->addPermanentWidget(check);
    auto* copy = new QPushButton(QStringLiteral("复制版本信息"), bar);
    copy->setObjectName("copyVersionInformation");
    copy->setToolTip(QStringLiteral("复制税参谋当前版本号"));
    bar->addPermanentWidget(copy);
    QObject::connect(check, &QPushButton::clicked, &client, [&client] { emit client.HostAction("updates"); });
    QObject::connect(copy, &QPushButton::clicked, bar, [] {
        QApplication::clipboard()->setText(QCoreApplication::applicationVersion());
    });
}
