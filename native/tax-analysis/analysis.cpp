// Adapter for the same 2.0.0.1219 analysis and invoice engines as the desktop UI.
// The host supplies temporary local input files. No workspace or report files are opened here.
#include "analysisparameters.h"
#include "legacybusinessanalysisadapter.h"
#include "invoiceimportcontroller.h"

#include <QCoreApplication>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QFile>
#include <cstdio>

namespace {
QJsonArray options(const QList<AnalysisParameterOption>& items)
{
    QJsonArray result;
    for (const auto& item : items)
        result.append(QJsonObject{{"value", item.value}, {"label", item.label}});
    return result;
}

QJsonObject fail(const QString& reason)
{
    return {{"ok", false}, {"error", reason}};
}

QJsonObject direction(const InvoiceDirectionSummary& value)
{
    QJsonObject products, parties;
    for (auto it = value.products.begin(); it != value.products.end(); ++it)
        products.insert(it.key(), it.value());
    for (auto it = value.counterparties.begin(); it != value.counterparties.end(); ++it)
        parties.insert(it.key(), it.value());
    return {{"count", value.invoiceCount}, {"lines", value.rowCount},
            {"negative", value.negativeCount}, {"void", value.voidCount},
            {"risk", value.riskCount}, {"exceptions", value.exceptionRowCount},
            {"amount", value.amount}, {"tax", value.taxAmount}, {"total", value.totalAmount},
            {"products", products}, {"counterparties", parties}};
}

QJsonObject analyze(const QJsonObject& request)
{
    if (request["op"] == QJsonValue("options")) {
        return {{"ok", true}, {"industry", options(AnalysisIndustryOptions())},
                {"taxpayerType", options(AnalysisTaxpayerTypeOptions())},
                {"enterpriseSize", options(AnalysisEnterpriseSizeOptions())},
                {"region", options(AnalysisRegionOptions())}};
    }
    const auto first = request["first"].toString();
    const auto second = request["second"].toString();
    AnalysisParameters parameters;
    parameters.industry = request["industry"].toString();
    parameters.taxpayerType = request["taxpayerType"].toString();
    parameters.enterpriseSize = request["enterpriseSize"].toString();
    parameters.region = request["region"].toString();
    bool known = false;
    for (const auto& industry : AnalysisIndustryOptions())
        if (industry.value == parameters.industry) known = true;
    if (!known) return fail(QStringLiteral("请选择行业"));
    if (request["op"] == QJsonValue("invoice")) {
        InvoiceAnalysisResult data;
        QString error;
        if (!InvoiceImportController().ImportAndAnalyze(first, second, QString(), data, error))
            return fail(error);
        return {{"ok", true}, {"company", data.companyName},
                {"purchase", direction(data.purchase)}, {"sales", direction(data.sales)},
                {"findings", QJsonArray::fromStringList(data.findings)},
                {"recommendations", QJsonArray::fromStringList(data.recommendations)}};
    }
    if (request["op"] != QJsonValue("financial"))
        return fail(QStringLiteral("未知分析类型"));
    const QString module = "financial-statements";
    QStringList files{first};
    if (!second.isEmpty()) files.append(second);
    LegacyBusinessAnalysisAdapter adapter;
    const auto valid = adapter.Validate(module, files, parameters);
    if (!valid.passed) return fail(valid.message);
    const auto result = adapter.Review(module, files, parameters);
    if (!result.succeeded) return fail(result.message);
    const auto& s = result.summary;
    QJsonArray metrics;
    for (const auto& v : s.dashboardValues)
        metrics.append(QJsonObject{{"label", v.label}, {"value", v.value}, {"percent", v.percentage}});
    return {{"ok", true}, {"company", s.company}, {"period", s.period}, {"context", s.context},
            {"unit", s.dashboardAmountUnit}, {"metrics", metrics}, {"taxScore", s.taxScore},
            {"financialConclusion", s.financialConclusion}, {"taxConclusion", s.taxConclusion},
            {"financialAdvantages", QJsonArray::fromStringList(s.financialAdvantages)},
            {"financialRisks", QJsonArray::fromStringList(s.financialRisks)},
            {"financialActions", QJsonArray::fromStringList(s.financialActions)},
            {"taxAdvantages", QJsonArray::fromStringList(s.taxAdvantages)},
            {"taxRisks", QJsonArray::fromStringList(s.taxRisks)}};
}
}

int main(int argc, char** argv)
{
    QCoreApplication app(argc, argv);
    QFile input;
    if (!input.open(stdin, QIODevice::ReadOnly)) return 1;
    const auto request = QJsonDocument::fromJson(input.readLine(65536)).object();
    auto output = analyze(request);
    output.insert("version", "ecef32ca");
    const auto bytes = QJsonDocument(output).toJson(QJsonDocument::Compact);
    return fwrite(bytes.constData(), 1, bytes.size(), stdout) == size_t(bytes.size()) ? 0 : 1;
}
