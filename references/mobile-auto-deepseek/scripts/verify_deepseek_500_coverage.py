import argparse
import json
import subprocess
import sys


CODE_FIELD = "探针单值编码"
ROUND_FIELD = "抓取轮次"
PLATFORM_FIELD = "AI平台"


def run_lark(lark_cli, args):
    proc = subprocess.run(
        [lark_cli, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    output = (proc.stdout or proc.stderr or "").strip()
    try:
        payload = json.loads(output)
    except json.JSONDecodeError:
        raise RuntimeError(f"lark-cli returned non-JSON output: {output}")
    if proc.returncode != 0 or not payload.get("ok"):
        raise RuntimeError(json.dumps(payload, ensure_ascii=False, indent=2))
    return payload.get("data", {})


def normalize_text(value):
    if value is None:
        return ""
    if isinstance(value, list):
        return ",".join(normalize_text(item) for item in value if normalize_text(item))
    return str(value).strip()


def list_records(lark_cli, base_token, table_id, fields):
    offset = 0
    rows = []
    while True:
        args = [
            "base",
            "+record-list",
            "--base-token",
            base_token,
            "--table-id",
            table_id,
        ]
        for field in fields:
            args.extend(["--field-id", field])
        args.extend(["--offset", str(offset), "--limit", "200", "--format", "json"])
        data = run_lark(lark_cli, args)
        page_rows = data.get("data") or []
        page_fields = data.get("fields") or fields
        rows.extend(dict(zip(page_fields, row)) for row in page_rows)
        if not data.get("has_more") or not page_rows:
            break
        offset += len(page_rows)
    return rows


def parse_input_table(value):
    if "=" not in value:
        raise argparse.ArgumentTypeError("input table must use ROUND=TABLE_ID, for example NO.1=tblxxx")
    round_name, table_id = value.split("=", 1)
    round_name = round_name.strip()
    table_id = table_id.strip()
    if not round_name or not table_id:
        raise argparse.ArgumentTypeError("input table round and table_id cannot be empty")
    return round_name, table_id


def main():
    parser = argparse.ArgumentParser(description="Verify DeepSeek 500-run coverage against Feishu answer table.")
    parser.add_argument("--base-token", required=True)
    parser.add_argument("--answer-table-id", required=True)
    parser.add_argument("--platform", default="DeepSeek移动端")
    parser.add_argument("--lark-cli", default="lark-cli")
    parser.add_argument("--input-table", action="append", type=parse_input_table, required=True)
    args = parser.parse_args()

    expected = set()
    expected_by_round = {}
    for round_name, table_id in args.input_table:
        rows = list_records(args.lark_cli, args.base_token, table_id, [CODE_FIELD])
        codes = {normalize_text(row.get(CODE_FIELD)) for row in rows}
        codes.discard("")
        keys = {(round_name, code) for code in codes}
        expected.update(keys)
        expected_by_round[round_name] = {"tableId": table_id, "count": len(keys)}

    answer_rows = list_records(
        args.lark_cli,
        args.base_token,
        args.answer_table_id,
        [PLATFORM_FIELD, ROUND_FIELD, CODE_FIELD],
    )
    actual_counts = {}
    for row in answer_rows:
        platform = normalize_text(row.get(PLATFORM_FIELD))
        if platform != args.platform:
            continue
        round_name = normalize_text(row.get(ROUND_FIELD))
        code = normalize_text(row.get(CODE_FIELD))
        if not round_name or not code:
            continue
        key = (round_name, code)
        actual_counts[key] = actual_counts.get(key, 0) + 1

    actual = set(actual_counts)
    missing = sorted(expected - actual)
    extra = sorted(actual - expected)
    duplicates = sorted((key, count) for key, count in actual_counts.items() if key in expected and count > 1)

    report = {
        "platform": args.platform,
        "expectedTotal": len(expected),
        "coveredExpected": len(expected & actual),
        "missingCount": len(missing),
        "extraCount": len(extra),
        "duplicateExpectedKeys": len(duplicates),
        "expectedByRound": expected_by_round,
        "missing": [{"round": item[0], "code": item[1]} for item in missing],
        "extra": [{"round": item[0], "code": item[1]} for item in extra],
        "duplicates": [{"round": item[0][0], "code": item[0][1], "count": item[1]} for item in duplicates],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not missing else 2


if __name__ == "__main__":
    sys.exit(main())
