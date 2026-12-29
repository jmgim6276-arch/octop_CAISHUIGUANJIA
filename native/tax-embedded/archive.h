#pragma once

#include <QString>
#include <QSaveFile>

struct InvoiceAnalysisResult;

// Called only after Qt's own publication/validation succeeds, on the UI thread.
namespace EmbeddedArchive {
QString taxpayer(const InvoiceAnalysisResult& invoices);
bool initialize(const QString& directory, const QString& customer);
bool commit(QSaveFile& result, const QString& path, const QString& title);
void report(const QString& path, const QString& kind, const QString& title,
            const QString& company = {}, const QString& period = {}, const QString& creditCode = {});
void calculation(const QString& title, const QString& html);
}
