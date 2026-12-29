#pragma once

#include "accountclient.h"
#include "accounttransport.h"
#include "contentsync.h"
#include <QDateTime>
#include <QPointer>
#include <QTemporaryDir>
#include <QUuid>
#include <functional>
#include <memory>

// A workspace grant is optional. Never use the payroll bearer, the independent
// account store, or a previous workspace's files to satisfy either capability.
class EmbeddedWorkspace final : public QObject {
    AccountClient& client;
    QUrl origin;
    QByteArray content, feedback;
    QElapsedTimer clock;
    qint64 until = 0, deadline = 0;
    quint64 generation = 0;
    bool submitting = false, ready = false, verified = false;
    using Directory = std::shared_ptr<QTemporaryDir>;
    Directory active, staging, retired;
    ContentCatalog::Snapshot candidate;
    QList<QJsonObject> files;

    static QByteArray ticket(const QJsonValue& field) {
        const QString value = field.toString();
        static const QRegularExpression allowed("\\A[A-Za-z0-9_.:-]{64,1024}\\z");
        return allowed.match(value).hasMatch() ? value.toLatin1() : QByteArray();
    }

    bool current() const {
        return client.HasSession() && until > QDateTime::currentMSecsSinceEpoch()
            && clock.elapsed() < deadline;
    }

    void publish(const QString& status) {
        client.setProperty("contentReady", ready);
        client.setProperty("contentStatus", status);
        client.setProperty("feedbackAllowed", current() && !feedback.isEmpty());
        client.setProperty("feedbackSending", submitting);
        emit client.Changed();
    }

    void fetch(const QString& path, const QByteArray& data, std::function<void(const AccountReply&)> done) {
        const bool read = data.isEmpty();
        auto* request = new AccountTransport(origin, path, data, read ? content : feedback,
                                              read, nullptr, read ? 16 * 1024 * 1024 : 65536);
        const auto requestGeneration = generation;
        // AccountTransport owns the request bytes until the thread is finished.
        // Disconnect automatically on window teardown or credential rotation.
        connect(request, &QThread::finished, this, [this, request, requestGeneration, done] {
            if (generation != requestGeneration) return;
            if (!current()) { reset(); return; }
            done(request->reply);
        });
        connect(request, &QThread::finished, request, &QObject::deleteLater);
        request->start();
    }

    void submit(const QString& id, const QString& value) {
        if (!current() || feedback.isEmpty() || submitting || QUuid(id).isNull()
            || value.trimmed().isEmpty() || value.toUcs4().size() > 200) return;
        submitting = true;
        client.setProperty("feedbackSending", true);
        emit client.Changed();
        const auto body = QJsonDocument(QJsonObject{{"submission_id", id}, {"content", value}})
                              .toJson(QJsonDocument::Compact);
        fetch("/api/v2/feedback", body, [this](const AccountReply& reply) {
            submitting = false;
            client.setProperty("feedbackSending", false);
            const auto data = QJsonDocument::fromJson(reply.body).object();
            const bool ok = reply.error.isEmpty() && reply.status == 201
                && data["code"].toString() == "feedback_submitted"
                && !QUuid(data["feedback_id"].toString()).isNull();
            QString message = ok ? QStringLiteral("提交成功，客服将在后台查看并处理您的意见。")
                : QStringLiteral("提交未完成，请检查网络后重试。填写内容已保留。");
            if (reply.status == 401 || reply.status == 403) {
                feedback.fill(0); feedback.clear();
                client.setProperty("feedbackAllowed", false);
                message = QStringLiteral("反馈授权已失效，请刷新账号状态。填写内容已保留。");
            } else if (reply.status == 429) {
                message = QStringLiteral("提交较频繁，请稍后再试。填写内容已保留。");
            } else if (reply.status == 409) {
                message = QStringLiteral("提交内容已变化，请修改内容后重新提交。");
            }
            emit client.FeedbackFinished(ok, message);
            emit client.Changed();
        });
    }

    void failed(int status = 0) {
        ready = false;
        staging.reset();
        files.clear();
        if (status == 401 || status == 403) {
            content.fill(0); content.clear();
            discardActive();
        }
        publish(active ? QStringLiteral("新资料未通过下载或校验，本轮仍使用已验证的资料。")
                       : QStringLiteral("云端资料未能同步，当前使用随包资料。可刷新账号状态后重试。"));
    }

    void next() {
        if (!current()) { reset(); return; }
        if (files.isEmpty()) {
            ready = true;
            publish(QStringLiteral("新资料已下载，应用后将重新打开税参谋工作区。"));
            return;
        }
        const auto entry = files.takeFirst();
        // ParseManifest validated that this is the exact relative URL of the
        // selected version. No URL supplied by the server can change origin.
        fetch(entry["url"].toString(), {}, [this, entry](const AccountReply& reply) {
            if (!reply.error.isEmpty() || reply.status != 200 ||
                !ContentCatalog::SavePayload(candidate.directory, entry, reply.body)) {
                failed(reply.status); return;
            }
            next();
        });
    }

    void download() {
        publish(QStringLiteral("正在校验云端资料，可继续使用当前工作区。"));
        fetch("/api/v2/content/manifest", {}, [this](const AccountReply& reply) {
            if (!reply.error.isEmpty() || reply.status != 200 ||
                !ContentCatalog::ParseManifest(reply.body, &candidate)) {
                failed(reply.status); return;
            }
            if (active && candidate.entries == ContentCatalog::Current().entries &&
                candidate.selectedOn == ContentCatalog::Current().selectedOn) {
                publish(QStringLiteral("当前资料已是最新版本。")); return;
            }
            staging = std::make_shared<QTemporaryDir>();
            if (!staging->isValid()) { failed(); return; }
            candidate.directory = staging->path();
            qint64 total = 0;
            for (const auto& item : candidate.entries) {
                if (!ContentCatalog::Available(item, candidate.selectedOn)) continue;
                total += item["bytes"].toInt();
                if (total > 128 * 1024 * 1024) { failed(); return; }
                files.append(item);
            }
            next();
        });
    }

    void discardActive() {
        if (!active) return;
        retired = std::move(active);
        if (!deferRetirement) finishRetirement();
        emit client.WorkspaceContentCleared();
    }

    void invalidate() {
        ++generation;
        if (submitting) {
            submitting = false;
            client.setProperty("feedbackSending", false);
            emit client.FeedbackFinished(false, QStringLiteral("授权发生变化，请确认后重试。填写内容已保留。"));
        }
        until = deadline = 0;
        feedback.fill(0); feedback.clear();
        content.fill(0); content.clear();
        verified = ready = false;
        files.clear();
        staging.reset();
        candidate = ContentCatalog::Snapshot();
    }

public:
    explicit EmbeddedWorkspace(AccountClient& account) : client(account) {
        clock.start();
        connect(&client, &AccountClient::WorkspaceFeedback, this, &EmbeddedWorkspace::submit);
    }
    ~EmbeddedWorkspace() override { if (active || retired) ContentCatalog::Reset(); }

    // In the running application users can be editing or exporting with the old
    // catalog. Hide those surfaces immediately, then release the files only
    // after their worker threads have joined. Headless tests have no such users.
    bool deferRetirement = false;
    bool retiring() const { return bool(retired); }
    void finishRetirement() {
        if (!retired) return;
        ContentCatalog::Reset();
        retired.reset();
    }

    void reset() {
        invalidate();
        discardActive();
        publish(QStringLiteral("当前使用随包资料，尚未获得云端资料授权。"));
    }
    void expire() { if (until && !current()) reset(); }
    void apply(const QUrl& endpoint, const QJsonObject& grant, const QByteArray& payroll, qint64 limit) {
        expire();
        invalidate();
        origin = endpoint;
        const auto now = QDateTime::currentMSecsSinceEpoch();
        const auto seconds = grant.value("expires_at").toDouble();
        if (seconds <= now / 1000.0 || seconds > 32503680000.0) { reset(); return; }
        until = qMin(limit, qint64(seconds * 1000.0));
        deadline = clock.elapsed() + until - now;
        content = ticket(grant["content_token"]);
        feedback = ticket(grant["feedback_token"]);
        if (feedback == payroll || content == payroll || (!content.isEmpty() && content == feedback)) {
            reset(); return;
        }
        if (!content.isEmpty()) download();
        else {
            discardActive();
            publish(QStringLiteral("当前使用随包资料，尚未获得云端资料授权。"));
        }
    }

    bool pending() const { return ready && current(); }
    // Only called at a workspace boundary. Qt's original validation temporarily
    // selects the candidate while checking the official parameter schemas.
    bool validate() {
        if (retired || !pending() || submitting) return false;
        if (!verified && !ValidateWorkspaceContent(candidate)) { failed(); return false; }
        verified = true;
        return current();
    }
    bool activate() {
        if (!validate()) return false;
        ContentCatalog::Current() = candidate;
        active = std::move(staging);
        ready = false;
        publish(QStringLiteral("已应用云端资料，共 %1 项。").arg(candidate.entries.size()));
        return true;
    }
};
