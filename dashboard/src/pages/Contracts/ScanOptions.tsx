import { Select } from "antd";
import { useTranslation } from "react-i18next";
import type { ContractOptions } from "../../api/modules/contracts";

export default function ScanOptions({
  value,
  setValue,
  disabled,
}: {
  value: ContractOptions;
  setValue: (value: ContractOptions) => void;
  disabled: boolean;
}) {
  const { t } = useTranslation(undefined, { keyPrefix: "contracts" });
  return (
    <>
      <label>
        {t("stance")}
        <Select
          aria-label={t("stance")}
          value={value.stance}
          disabled={disabled}
          onChange={(stance) => setValue({ ...value, stance })}
          options={["甲方", "乙方", "中立"].map((v) => ({
            label: t(v),
            value: v,
          }))}
        />
      </label>
      <label>
        {t("mode")}
        <Select
          aria-label={t("mode")}
          value={value.mode}
          disabled={disabled}
          onChange={(mode) => setValue({ ...value, mode })}
          options={["all", "general", "tax"].map((v) => ({
            label: t(v),
            value: v,
          }))}
        />
      </label>
    </>
  );
}
