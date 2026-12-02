"""Create customer folders inside the expert workspace without overwriting files."""

import argparse
import json
import re
from pathlib import Path

DIRECTORIES = (
    "01_证照/营业执照",
    "01_证照/开户许可证",
    "01_证照/其他证照",
    "02_发票/进项发票",
    "02_发票/销项发票",
    "03_合同/采购合同",
    "03_合同/销售合同",
    "04_银行流水/银行回单",
    "04_银行流水/对账单",
    "05_记账凭证",
    "06_报表",
    "07_报税资料",
    "08_上下游汇总/进项清单",
    "08_上下游汇总/销项清单",
)


def create(root: Path, company: str) -> dict:
    if (
        not company
        or company != company.strip()
        or company.endswith(".")
        or re.search(r'[<>:"/\\|?*\x00-\x1f]', company)
        or company in (".", "..")
        or re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", company)
    ):
        raise ValueError("企业名称包含无效路径字符或保留名")
    root = root.resolve()
    target = (root / company).resolve()
    if not target.is_relative_to(root):
        raise ValueError("客户目录必须位于资料根目录内")
    paths = [(target / name).resolve() for name in DIRECTORIES]
    if any(not path.is_relative_to(target) for path in paths):
        raise ValueError("客户目录中的链接指向授权范围外")
    created, reused = [], []
    for path in paths:
        existed = path.is_dir()
        path.mkdir(parents=True, exist_ok=True)
        (reused if existed else created).append(str(path))
    return {"company": company, "root": str(target), "created": created, "reused": reused}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd() / "客户资料")
    parser.add_argument("--company", required=True)
    args = parser.parse_args()
    print(json.dumps(create(args.root, args.company), ensure_ascii=False))
