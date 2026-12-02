"""Copy the packaged blank bank-reconciliation template to a new work file."""

import argparse
import shutil
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parents[1] / "templates/银行余额调节表模板_v2.xlsx"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with TEMPLATE.open("rb") as source, args.output.open("xb") as dest:
        shutil.copyfileobj(source, dest)
    print(args.output)
