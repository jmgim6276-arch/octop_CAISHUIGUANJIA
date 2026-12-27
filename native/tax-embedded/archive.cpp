#include "archive.h"
#include "invoiceimportcontroller.h"

#include <QBuffer>
#include <QCryptographicHash>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QJsonDocument>
#include <QJsonObject>
#include <QRegularExpression>
#include <QSaveFile>
#include <QSet>
#include <QUuid>
#include <windows.h>

namespace EmbeddedArchive {
namespace {
QString root, customerId;
QSet<QByteArray> staged;
const qint64 limit = 64LL * 1024 * 1024;

bool regular(const QString& path, bool directory) {
    const QString name = QDir::toNativeSeparators(path);
    const DWORD attrs = GetFileAttributesW(reinterpret_cast<const wchar_t*>(name.utf16()));
    return attrs != INVALID_FILE_ATTRIBUTES && !(attrs & FILE_ATTRIBUTE_REPARSE_POINT)
           && bool(attrs & FILE_ATTRIBUTE_DIRECTORY) == directory;
}

void send(const QByteArray& line) {
    DWORD sent = 0;
    WriteFile(GetStdHandle(STD_OUTPUT_HANDLE), line.constData(), DWORD(line.size()), &sent, nullptr);
}

void publish(QIODevice& input, const QString& suffix, const QString& kind,
             const QString& title, const QString& company, const QString& period, const QString& creditCode) {
    if (input.size() > limit) return send("REPORT_ERROR too_large\n");
    if (!regular(root, true) || title.isEmpty() || title.size() > 512
        || company.size() > 300 || period.size() > 128 || input.size() <= 0)
        return send("REPORT_ERROR invalid_report\n");
    const auto id = QUuid::createUuid().toString().mid(1, 36).remove('-').toLower();
    const auto name = id + "." + suffix;
    const QDir folder(root);
    const auto path = folder.filePath(name);
    const auto metadata = folder.filePath(id + ".json");
    if (QFileInfo::exists(path) || QFileInfo::exists(metadata)) return send("REPORT_ERROR collision\n");
    const QString subject = company == QStringLiteral("未知企业") ? QString() : company;
    QJsonObject fields{{"kind", kind}, {"title", title}, {"company", subject},
                       {"customer_id", customerId}, {"credit_code", creditCode}};
    if (!period.isEmpty()) fields.insert("period", period);
    QCryptographicHash hash(QCryptographicHash::Sha256);
    auto identity = fields;
    // A scenario and its containing workspace can both handle one successful save.
    if (kind == "smart-tax") identity.remove("title");
    hash.addData(QJsonDocument(identity).toJson(QJsonDocument::Compact));
    hash.addData(suffix.toLatin1());

    // Finalize the attachment before exposing the manifest. The host owns both
    // from the manifest commit onward, including recovery after a broken pipe.
    QSaveFile output(path);
    if (!output.open(QIODevice::WriteOnly)) return send("REPORT_ERROR storage\n");
    qint64 remaining = input.size();
    while (remaining > 0) {
        const QByteArray block = input.read(qMin<qint64>(remaining, 128 * 1024));
        if (block.isEmpty() || output.write(block) != block.size()) return send("REPORT_ERROR storage\n");
        hash.addData(block);
        remaining -= block.size();
    }
    const auto digest = hash.result();
    if (!input.atEnd()) return send("REPORT_ERROR file_changed\n");
    if (staged.contains(digest)) return;
    fields.insert("file", name);
    fields.insert("event_id", id);
    const auto json = QJsonDocument(fields).toJson(QJsonDocument::Compact);
    const auto event = "REPORT " + json + "\n";
    if (event.size() > 16384 || !output.commit()) return send("REPORT_ERROR storage\n");
    QSaveFile manifest(metadata);
    if (!manifest.open(QIODevice::WriteOnly) || manifest.write(json) != json.size() || !manifest.commit()) {
        QFile::remove(path);
        return send("REPORT_ERROR storage\n");
    }
    staged.insert(digest);
    send(event);
}
}

QString taxpayer(const InvoiceAnalysisResult& invoices) {
    // Mirror InvoiceImportController::SubjectProblem. Never take the ID of
    // a supplier/customer, or guess an ID from a name or report preview.
    static const QRegularExpression format("\\A(?=.*[0-9])[A-Z0-9]{15,20}\\z");
    QString id;
    for (const bool purchase : {true, false}) {
        for (const auto& row : purchase ? invoices.purchaseRecords : invoices.salesRecords) {
            const QString value = (purchase ? row.buyerTaxId : row.sellerTaxId).trimmed().toUpper();
            if (value.isEmpty()) continue;
            if (value.size() == 16 || value.size() == 19 || !format.match(value).hasMatch()
                || value == QString(value.size(), value.at(0)) || (!id.isEmpty() && id != value)) return {};
            id = value;
        }
    }
    return id;
}

bool initialize(const QString& directory, const QString& customer) {
    if (!root.isEmpty() || customer.size() > 128) return false;
    const QString path = QDir::cleanPath(QDir::fromNativeSeparators(directory));
    if (!QDir::isAbsolutePath(path) || !path.mid(1).startsWith(":/") || path.size() <= 3
        || !regular(path, true) || QFileInfo(path).canonicalFilePath().isEmpty()) return false;
    root = path;
    customerId = customer;
    return true;
}

void report(const QString& path, const QString& kind, const QString& title,
            const QString& company, const QString& period, const QString& creditCode) {
    static const QSet<QString> extensions{"html", "pptx", "docx", "csv", "xlsx"};
    const auto suffix = QFileInfo(path).suffix().toLower();
    if (root.isEmpty()) return;
    if (!extensions.contains(suffix) || !regular(path, false)) return send("REPORT_ERROR invalid_report\n");
    QFile input(path);
    if (!input.open(QIODevice::ReadOnly)) return send("REPORT_ERROR unreadable\n");
    publish(input, suffix, kind, title, company, period, creditCode);
}

bool commit(QSaveFile& result, const QString& path, const QString& title) {
    if (!result.commit()) return false;
    report(path, "smart-tax", title);
    return true;
}

void calculation(const QString& title, const QString& html) {
    if (root.isEmpty() || html.isEmpty()) return;
    QBuffer input;
    input.setData(html.toUtf8());
    if (input.open(QIODevice::ReadOnly)) publish(input, "html", "smart-tax", title, {}, {}, {});
}
}
