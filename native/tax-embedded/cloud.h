#pragma once

#include "accountclient.h"
#include "embeddedworkspace.h"
#include "accounttransport.h"
#include "payslipaccountservice.h"
#include <QCryptographicHash>
#include <QDateTime>
#include <QRegularExpression>
#include <QStandardPaths>
#include <QTemporaryDir>
#include <QUuid>

// The host owns login, renewal and logout. Don't call AccountClient::Start:
// its standalone implementation would read and write a long-lived session.
class EmbeddedAccount final {
    QTemporaryDir temporary;
    QString subject, device;
    QUrl endpoint;
    qint64 expires = 0;

    static QString payrollRoot(const QString& customer) {
        const auto key = QCryptographicHash::hash(customer.toUtf8(), QCryptographicHash::Sha256).toHex();
        // AppLocalDataLocation already includes the authenticated manager profile.
        // Native recovery also partitions records by service origin and cloud account.
        return QStandardPaths::writableLocation(QStandardPaths::AppLocalDataLocation)
                + "/payroll-mail/" + QString::fromLatin1(key);
    }
public:
    AccountClient client;
    PayslipAccountService payroll;
    EmbeddedWorkspace workspace;
    QTimer refreshTimeout;

    EmbeddedAccount(WorkAuthorization* local, const QString& customer)
        : client(QUrl(), temporary.path(), true, local),
          payroll(&client, QUrl(), QStandardPaths::isTestModeEnabled()
                  ? temporary.path() + "/payroll" : payrollRoot(customer)), workspace(client) {
        client.m_localWork = true;
        refreshTimeout.setSingleShot(true);
        QObject::connect(&refreshTimeout, &QTimer::timeout, &client, [this] {
            client.setProperty("refreshPending", false);
            client.m_message = QStringLiteral("暂未收到刷新结果，请检查管家连接后重试。");
            emit client.Changed();
        });
        clear();
    }

    void refreshing() {
        client.setProperty("refreshPending", true);
        client.m_message = QStringLiteral("正在通过财税管家刷新账号状态及资料…");
        refreshTimeout.start(20000);
        emit client.Changed();
    }

    bool activateContent() { return workspace.activate(); }

    void clear() {
        refreshTimeout.stop();
        client.setProperty("refreshPending", false);
        client.setProperty("cloudExpiry", qint64(0));
        expires = 0;
        client.m_started = false;
        client.m_access.fill(0);
        client.m_access.clear();
        client.m_accessDeadline = 0;
        client.m_info = QJsonObject();
        client.m_message = QStringLiteral("当前使用财税管家登录。云端账号暂未连接，本地功能可继续使用。");
        client.InvalidatePayrollContext();
        workspace.reset();
    }

    void checkExpiry() {
        workspace.expire();
        if (expires && (QDateTime::currentMSecsSinceEpoch() >= expires
                        || client.m_clock.elapsed() >= client.m_accessDeadline)) clear();
    }

    void apply(const QJsonObject& cloud) {
        const QUrl origin(cloud["origin"].toString(), QUrl::StrictMode);
        const auto info = cloud["info"].toObject();
        const auto scopes = info["scope"].toArray();
        const auto account = cloud["account_id"].toString();
        const auto id = cloud["device_id"].toString();
        const auto access = cloud["access_token"].toString();
        const double until = cloud["expires_at"].toDouble() * 1000.0;
        const auto now = QDateTime::currentMSecsSinceEpoch();
        if (!AccountTransport::ValidOrigin(origin, true)
            || !QRegularExpression("\\A[1-9][0-9]{0,30}\\z").match(account).hasMatch()
            || QUuid(id).isNull() || !QRegularExpression("\\A[A-Za-z0-9_-]{64}\\z").match(access).hasMatch()
            || until <= now || until > now + 901000
            || info["account_id"].toString() != account || info["status"] != "active"
            || !info["can_start_work"].toBool() || !scopes.contains("account:read")
            || !scopes.contains("payroll-mail")
            || (!subject.isEmpty() && (account != subject || origin != endpoint || id != device))) {
            clear();
            return;
        }
        if (!client.m_access.isEmpty() && info["authorization_revision"] != client.m_info["authorization_revision"])
            clear();
        subject = account;
        endpoint = origin;
        device = id;
        client.m_origin = payroll.m_origin = endpoint;
        client.m_state.insert("device_id", id);
        client.m_info = info;
        client.m_access.fill(0);
        client.m_access = access.toLatin1();
        expires = qint64(until);
        client.m_accessDeadline = client.m_clock.elapsed() + expires - now;
        client.m_started = true;
        refreshTimeout.stop();
        client.setProperty("refreshPending", false);
        client.setProperty("cloudExpiry", expires);
        client.m_message = QStringLiteral("已通过财税管家登录。云端工资条会话有效。");
        workspace.apply(origin, cloud["workspace"].toObject(), client.m_access, expires);
    }
};
