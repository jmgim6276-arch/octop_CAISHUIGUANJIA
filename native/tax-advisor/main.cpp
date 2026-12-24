#include "smarttaxengine.h"
#include <QCoreApplication>
#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QRegularExpression>
#include <cmath>
#include <cstdio>

namespace {
const QString version = QStringLiteral("ecef32ca");
using Numbers = QMap<QString, double>;

QJsonObject error(const QString& message, const QString& field = {})
{
    return {{"ok", false}, {"version", version}, {"error", message}, {"errorField", field}};
}

QJsonArray describe(const QList<SmartTaxField>& fields)
{
    const QStringList kinds = {"money", "number", "choice", "date"};
    QJsonArray list;
    for (const auto& f : fields) {
        QJsonArray values;
        for (double value : f.optionValues) values.append(value);
        list.append(QJsonObject{
            {"id", f.id}, {"label", f.label}, {"kind", kinds.at(f.kind)}, {"hint", f.hint},
            {"minimum", f.minimum}, {"maximum", f.maximum}, {"integer", f.integer || f.id == "months"},
            {"hasDefault", f.hasDefault}, {"defaultValue", f.defaultValue},
            {"options", QJsonArray::fromStringList(f.options)}, {"optionValues", values}});
    }
    return list;
}

QJsonObject catalog()
{
    QJsonArray list;
    for (const auto& s : SmartTaxEngine::Scenarios()) {
        list.append(QJsonObject{
            {"id", s.id}, {"title", s.title}, {"category", s.category}, {"basis", s.basis},
            {"description", s.description}, {"fields", describe(s.fields)},
            {"recordColumns", describe(s.recordColumns)}, {"recordLimit", SmartTaxEngine::RecordLimit(s.id)}});
    }
    return {{"ok", true}, {"version", version}, {"scenarios", list}};
}

bool readNumbers(const QJsonValue& value, const QList<SmartTaxField>& fields, Numbers& target)
{
    if (!value.isObject()) return false;
    const auto object = value.toObject();
    for (const auto& field : fields) {
        if (!object.contains(field.id)) continue; // The engine reports missing fields by label.
        const auto number = object.value(field.id);
        if (!number.isDouble() || !std::isfinite(number.toDouble())) return false;
        target.insert(field.id, number.toDouble());
    }
    return target.size() == object.size();
}

QJsonObject numbers(const Numbers& source)
{
    QJsonObject object;
    for (auto i = source.cbegin(); i != source.cend(); ++i) object.insert(i.key(), i.value());
    return object;
}

// Convert only the engine's own report markup. No browser, script or asset loading.
QString reportText(QString html)
{
    if (html.isEmpty()) return {};
    const int head = html.indexOf("</head>", 0, Qt::CaseInsensitive);
    if (head >= 0) html.remove(0, head + 7);
    int start = 0;
    while ((start = html.indexOf("<script", start, Qt::CaseInsensitive)) >= 0) {
        const int end = html.indexOf("</script>", start, Qt::CaseInsensitive);
        html.remove(start, end < 0 ? html.size() - start : end + 9 - start);
    }
    html.replace(QRegularExpression("</(?:td|th)>", QRegularExpression::CaseInsensitiveOption), "\t");
    html.replace(QRegularExpression("</(?:p|h[1-6]|tr|li|div|section)>|<br\\s*/?>",
                                    QRegularExpression::CaseInsensitiveOption), "\n");
    html.remove(QRegularExpression("<[^>]*>"));
    html.replace("&nbsp;", " ").replace("&quot;", "\"").replace("&#39;", "'")
        .replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&");
    html.replace(QRegularExpression("[ \\t\\r]*\\n\\s*"), "\n");
    return html.trimmed();
}

QJsonObject serialize(const SmartTaxResult& r)
{
    if (!r.ok) return error(r.error, r.errorField);
    QJsonArray rows, records, batch, table;
    for (const auto& row : r.rows) {
        if (!std::isfinite(row.value)) return error(QStringLiteral("计算结果超出有效范围。"));
        rows.append(QJsonObject{
            {"id", row.id}, {"label", row.label}, {"explanation", row.explanation},
            {"value", row.value}, {"percent", row.percent}});
    }
    for (const auto& record : r.recordsInYuan) records.append(numbers(record));
    for (const auto& row : r.batchRows) {
        batch.append(QJsonObject{
            {"monthlySalary", row.monthlySalary}, {"annualBonus", row.annualBonus},
            {"tax", row.tax}, {"burdenPercent", row.burdenPercent}, {"net", row.net}});
    }
    for (const auto& row : r.capitalReductionTable) table.append(QJsonArray::fromStringList(row));
    return {{"ok", true}, {"version", version}, {"title", r.title}, {"source", r.source},
            {"basis", r.basis}, {"conclusion", r.conclusion}, {"notes", QJsonArray::fromStringList(r.notes)},
            {"rows", rows}, {"inputsInYuan", numbers(r.inputsInYuan)}, {"recordsInYuan", records},
            {"recordNames", QJsonArray::fromStringList(r.recordNames)}, {"batchRows", batch},
            {"capitalReductionTable", table}, {"invoiceUpliftPercent", r.invoiceUpliftPercent},
            {"detailText", reportText(r.detailHtml)}, {"reportText", reportText(r.reportHtml)}};
}

QJsonObject calculate(const QJsonObject& input, const SmartTaxScenario& scenario)
{
    SmartTaxRequest request;
    request.scenarioId = scenario.id;
    if (input.value("unit") == QStringLiteral("万元")) request.unit = SmartTaxRequest::TenThousandYuan;
    else if (input.contains("unit") && input.value("unit") != QStringLiteral("元"))
        return error(QStringLiteral("金额单位须为元或万元。"), "unit");
    if (!readNumbers(input.value("values"), scenario.fields, request.values))
        return error(QStringLiteral("请核对场景字段，并以数字提交各项参数。"), "values");

    for (const auto& key : {"records", "recordNames", "shareholders"})
        if (input.contains(key) && !input.value(key).isArray())
            return error(QStringLiteral("请检查列表格式。"), key);

    for (const auto& value : input.value("records").toArray()) {
        Numbers record;
        if (scenario.recordColumns.isEmpty() || !readNumbers(value, scenario.recordColumns, record))
            return error(QStringLiteral("请核对表格的字段和数值。"), "records");
        request.records.append(record);
    }
    for (const auto& name : input.value("recordNames").toArray()) {
        if (!name.isString() || request.records.isEmpty())
            return error(QStringLiteral("姓名或股东名称无效。"), "recordNames");
        request.recordNames.append(name.toString());
    }
    for (const auto& value : input.value("shareholders").toArray()) {
        const auto owner = value.toObject();
        if (scenario.id != "equity-structure" || owner.value("type").toInt(-1) < 0 ||
            !owner.value("share").isDouble() ||
            (owner.contains("generalPartner") && !owner.value("generalPartner").isBool()) ||
            (owner.contains("slotIndex") && owner.value("slotIndex").toInt(-2) < -1))
            return error(QStringLiteral("请核对股东身份、持股比例和席位。"), "shareholders");
        SmartTaxRequest::Shareholder shareholder;
        shareholder.type = owner.value("type").toInt();
        shareholder.share = owner.value("share").toDouble();
        shareholder.generalPartner = owner.value("generalPartner").toBool();
        shareholder.slotIndex = owner.value("slotIndex").toInt(-1);
        request.shareholders.append(shareholder);
    }
    return serialize(SmartTaxEngine::Calculate(request));
}

QJsonObject dispatch(const QByteArray& line)
{
    const auto input = QJsonDocument::fromJson(line).object();
    if (input.value("op") == "catalog") return catalog();
    if (input.value("op") != "calculate") return error(QStringLiteral("请求格式或操作无效。"));
    const auto id = input.value("scenarioId").toString();
    for (const auto& scenario : SmartTaxEngine::Scenarios())
        if (scenario.id == id) return calculate(input, scenario);
    return error(QStringLiteral("没有找到该算税场景。"), "scenarioId");
}
} // namespace

int main(int argc, char** argv)
{
    QCoreApplication app(argc, argv);
    QFile in, out;
    if (!in.open(stdin, QIODevice::ReadOnly) || !out.open(stdout, QIODevice::WriteOnly)) return 1;
    const int limit = 1024 * 1024;
    const auto line = in.readLine(limit + 2);
    const auto result = line.size() > limit ? error(QStringLiteral("请求过大。")) : dispatch(line);
    const auto json = QJsonDocument(result).toJson(QJsonDocument::Compact) + '\n';
    return out.write(json) == json.size() && out.flush() ? 0 : 1;
}
