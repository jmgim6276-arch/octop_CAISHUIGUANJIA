import { Empty } from "antd";
import { useTranslation } from "react-i18next";
import type { TaxScenario } from "../../api/modules/taxAdvisor";
import styles from "./index.module.less";

// 税参谋 2.0.0.1220 smarttaxworkspace.cpp · TaxCategory. The icon sheet uses this order.
const groups = [
  [
    "salary",
    "annual-planning batch-planning salary bonus-planning salary-raise boss-income multi-source-income people-planning income-forms severance monthly-payroll bonus salary-bonus allocation",
  ],
  ["retirement", "retirement-age pension"],
  [
    "personal-invoice",
    "labor labor-payments labor-settlement labor-net personal-business personal-business-net",
  ],
  ["internet-labor", "internet-labor"],
  [
    "individual",
    "individual-fixed individual-profit individual-levy individual-books business-income",
  ],
  ["business-comparison", "individual-company"],
  ["equity-structure", "equity-structure"],
  ["equity-income", "equity-income dividend"],
  ["business-entity", "business-entity"],
  ["capital", "capital-assessment"],
  ["reduction", "capital-reduction"],
  ["closure", "company-closure"],
  ["intermediary", "intermediary"],
  ["invoice-uplift", "invoice-uplift"],
  ["tax-burden", "vat-sales vat-credit"],
  ["tax-cost", "vat-cost income-cost"],
  ["invoice-tax", "invoice-general invoice-small corporate-income"],
  ["procurement", "procurement"],
  ["loan", "loan-personal loan-corporate"],
  ["construction", "affiliation"],
  ["property-sale", "property-sale"],
  ["property-rental", "property-rental"],
  ["vehicle-rental", "vehicle-rental"],
  ["vehicle-trade", "vehicle-purchase vehicle-sale"],
].map(([id, list]) => ({ id, scenarios: list.split(" ") }));

export function ScenarioCatalog({
  scenarios,
  query,
  choose,
}: {
  scenarios: TaxScenario[];
  query: string;
  choose: (group: TaxScenario[]) => void;
}) {
  const { t } = useTranslation();
  const byId = new Map(scenarios.map((s) => [s.id, s]));
  const term = query.trim().toLowerCase();
  const cards = groups.map(({ id, scenarios: ids }, index) => {
    const title = t("taxDesk.categories." + id);
    const items = ids.flatMap((key) => {
      const item = byId.get(key);
      if (!item) return [];
      byId.delete(key);
      return [item];
    });
    return { id, title, index, items };
  });
  // A newer engine may include scenarios that have no card in the bundled artwork.
  for (const item of byId.values())
    cards.push({ id: item.id, title: item.title, index: -1, items: [item] });
  const filtered = cards
    .map((card) => ({
      ...card,
      items: card.title.toLowerCase().includes(term)
        ? card.items
        : card.items.filter((item) =>
            [item.title, item.category, item.description, item.id].some(
              (text) => text?.toLowerCase().includes(term),
            ),
          ),
    }))
    .filter((card) => card.items.length);
  if (!filtered.length) return <Empty description={t("taxDesk.noMatches")} />;
  return (
    <div className={styles.catalog}>
      {filtered.map(({ id, title, index, items }) => (
        <button
          key={id}
          className={styles.category}
          type="button"
          title={items.map((item) => item.title).join(" · ")}
          onClick={() => choose(items)}
        >
          <span>
            {title}
            {term && (
              <small>{items.map((item) => item.title).join(" · ")}</small>
            )}
          </span>
          {index >= 0 && (
            <span
              aria-hidden
              className={styles.categoryIcon}
              style={{
                backgroundPosition: `${((index % 4) * 100) / 3}% ${
                  Math.floor(index / 4) * 20
                }%`,
              }}
            />
          )}
        </button>
      ))}
    </div>
  );
}
