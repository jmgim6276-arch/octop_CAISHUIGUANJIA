import { BRAND } from "../../config/brand";
import styles from "./ProductBrand.module.less";

interface ProductBrandProps {
  variant?: "compact" | "auth";
  collapsed?: boolean;
}

/** The original company wordmark and the product identity share one presentation. */
export default function ProductBrand({
  variant = "compact",
  collapsed = false,
}: ProductBrandProps) {
  if (collapsed) {
    return (
      <img
        className={styles.mark}
        src={BRAND.icon}
        alt={BRAND.pageTitle}
        width={32}
        height={32}
      />
    );
  }

  if (variant === "auth") {
    return (
      <div className={styles.auth}>
        <div className={styles.companyLogo}>
          <img
            src={BRAND.companyLogo}
            alt={BRAND.companyName}
            width={640}
            height={640}
          />
        </div>
        <strong className={styles.authName}>{BRAND.productName}</strong>
      </div>
    );
  }

  return (
    <div className={styles.compact}>
      <img
        className={styles.mark}
        src={BRAND.icon}
        alt=""
        aria-hidden="true"
        width={32}
        height={32}
      />
      <span className={styles.names}>
        <strong className={styles.product}>{BRAND.productName}</strong>
        <span className={styles.company}>{BRAND.companyName}</span>
      </span>
    </div>
  );
}
