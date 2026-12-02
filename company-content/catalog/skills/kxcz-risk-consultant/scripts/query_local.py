"""Query the bundled graph and card candidates in the local workspace."""
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.risk_query_executor import RiskQueryExecutor
parser = argparse.ArgumentParser()
parser.add_argument("question")
parser.add_argument("--output", required=True)
args = parser.parse_args()
client = RiskQueryExecutor()
try:
    result = client.execute(args.question)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(output.as_posix())
finally:
    client.close()
