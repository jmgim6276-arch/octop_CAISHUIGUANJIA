"""Check the Windows CLI against the matching private source checkout and its test vectors."""

import argparse
import json
import math
import os
import subprocess
from collections import defaultdict
from pathlib import Path

STATE = Path(__file__).resolve().parents[2] / ".dev-state"


def example(scenario):
    """Reproduce the synthetic data in SmartTaxTest::scenarioContracts."""
    name = scenario["id"]
    values = {f["id"]: f["defaultValue"] if f["hasDefault"] else 100000 for f in scenario["fields"]}
    data = {"op": "calculate", "scenarioId": name, "values": values, "unit": "元"}
    if scenario["recordColumns"]:
        data["records"] = [
            {f["id"]: f["defaultValue"] for f in scenario["recordColumns"]} for _ in range(2)
        ]
    if name == "monthly-payroll":
        data["records"][1]["month"] = 2
    elif name == "allocation":
        values.update(gross=240000, deductions=72000)
    elif name == "individual-fixed":
        values.update(assessedMonthly=30000)
    elif name == "equity-structure":
        data["shareholders"] = [{"type": 0, "share": 60}, {"type": 0, "share": 40}]
    return data


def convert(fields, numbers):
    for field in fields:
        if field["kind"] == "money":
            numbers[field["id"]] /= 10000


def compare(result, expected, label):
    rows = {row["id"]: row["value"] for row in result["rows"]}
    for key, value in expected.items():
        if key not in rows or not math.isclose(rows[key], value, rel_tol=0, abs_tol=1e-6):
            raise AssertionError((label, key, value, rows.get(key)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=STATE / "tax-advisor-cli.exe")
    parser.add_argument("--source", type=Path, default=STATE / "tax-current")
    parser.add_argument(
        "--full",
        action="store_true",
        help="Run every source dialog vector instead of first/middle/last.",
    )
    args = parser.parse_args()
    env = dict(os.environ)
    env.pop("SYY_INTERMEDIARY_ASSET_PATH", None)
    if not (args.cli.parent / "Qt5Core.dll").is_file():
        qt = Path.home() / "Qt"
        env["PATH"] = os.pathsep.join(
            [str(qt / "5.9/mingw53_32/bin"), str(qt / "Tools/mingw530_32/bin"), env["PATH"]]
        )
        env["SYY_INTERMEDIARY_ASSET_PATH"] = str(
            (args.source / "app/assets/intermediary").resolve()
        )

    def call(request, valid=True):
        response = subprocess.run(
            [str(args.cli.resolve())],
            input=json.dumps(request, ensure_ascii=False).encode() + b"\n",
            capture_output=True,
            env=env,
            check=True,
            timeout=30,
        )
        result = json.loads(response.stdout)
        if (
            result["version"] != "ba24bf33"
            or result["ok"] is not valid
            or (not valid and not result.get("error"))
        ):
            raise AssertionError((request.get("scenarioId"), result.get("error")))
        return result

    catalog = call({"op": "catalog"})
    scenarios = {s["id"]: s for s in catalog["scenarios"]}
    if len(scenarios) != 54 or catalog["version"] != "ba24bf33":
        raise AssertionError("Unexpected engine or scenario count")
    for name, scenario in scenarios.items():
        request = example(scenario)
        result = call(request)
        if not (result["rows"] or result["detailText"] or result["reportText"]):
            raise AssertionError(f"{name} has no result")
        if name in {"equity-structure", "company-closure", "intermediary"}:
            text = result["reportText"]
            if not text or any(
                marker in text.lower() for marker in ("<script", "base64,", "<style")
            ):
                raise AssertionError(f"Unexpected report text for {name}")
        request["unit"] = "万元"
        convert(scenario["fields"], request["values"])
        for record in request.get("records", []):
            convert(scenario["recordColumns"], record)
        wan = call(request)
        compare(wan, {row["id"]: row["value"] for row in result["rows"]}, name)
        if not result["rows"] and result["detailText"] != wan["detailText"]:
            raise AssertionError(f"Inconsistent text across units for {name}")
        request["values"].pop(scenario["fields"][0]["id"])
        call(request, valid=False)

    for mode in (1, 2):
        request = example(scenarios["annual-planning"])
        request["values"].update(
            linked=mode,
            socialMin=5000,
            socialMax=18000,
            pensionRate=8,
            fundMin=3000,
            fundMax=15000,
            fundRate=7,
        )
        result = call(request)
        # Fixture plans select 13,000 and 7,650 respectively, below the configured caps.
        salary = 13000 if mode == 1 else 7650
        expected = {"adjustedSocial": salary * 0.08}
        if mode == 2:
            expected["adjustedFund"] = salary * 0.07
        compare(result, expected, f"annual-planning linked={mode}")

    request = example(scenarios["salary"])
    for invalid in (
        {"unit": "美元"},
        {"records": [[]]},
        {"values": {"salary": "1000"}},
        {"values": {**request["values"], "extra": 1}},
    ):
        call({**request, **invalid}, valid=False)
    print(
        f"{len(scenarios)} scenarios checked in both units, including missing inputs. Linked modes checked."
    )

    vectors = defaultdict(list)
    oracle = args.source / "tests/smart-tax/dialog-oracle.json"
    for case in json.loads(oracle.read_text(encoding="utf-8")):
        vectors[case["scenario"]].append(case)
    count = 0
    for name, cases in vectors.items():
        for case in cases if args.full else [cases[0], cases[len(cases) // 2], cases[-1]]:
            request = example(scenarios[name])
            # The historical harness combines several dialogs' fields in a single row.
            request["values"].update(
                {k: v for k, v in case["input"].items() if k in request["values"]}
            )
            compare(call(request), case["output"], name)
            count += 1
    print(f"Matched {count} independent dialog vectors in {len(vectors)} scenarios.")


if __name__ == "__main__":
    main()
