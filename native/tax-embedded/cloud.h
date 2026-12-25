#pragma once

#include "accountclient.h"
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

    EmbeddedAccount(WorkAuthorization* local, const QString& customer)
        : client(QUrl(), temporary.path(), true, local),
          payroll(&client, QUrl(), QStandardPaths::isTestModeEnabled()
                  ? temporary.path() + "/payroll" : payrollRoot(customer)) {
        client.m_localWork = true;
        clear();
    }

    void clear() {
        expires = 0;
        client.m_started = false;
        client.m_access.fill(0);
        client.m_access.clear();
        client.m_accessDeadline = 0;
        client.m_info = QJsonObject();
        client.m_message = QStringLiteral("当前使用财税管家登录。云端账号暂未连接，本地功能可继续使用。");
        client.InvalidatePayrollContext();
        emit client.Changed();
    }

    void checkExpiry() {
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
        client.m_message = QStringLiteral("已通过财税管家登录税参谋。切换账号或退出登录，请在财税管家操作。");
        emit client.Changed();
    }
};
