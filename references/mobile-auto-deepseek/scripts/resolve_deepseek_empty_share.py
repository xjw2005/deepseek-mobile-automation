"""Map the current empty-share answer view back to exact input rows."""

import json
import subprocess
from pathlib import Path


LARK_CLI = r"C:\Users\12909\AppData\Local\Microsoft\WinGet\Packages\OpenJS.NodeJS.LTS_Microsoft.Winget.Source_8wekyb3d8bbwe\node-v24.18.0-win-x64\lark-cli.cmd"
BASE_TOKEN = "IecGb4gAaaZnCcsKpH5c2MTinle"
ANSWER_TABLE_ID = "tbl7aC0XVp1F8eVQ"
EMPTY_SHARE_VIEW_ID = "vewH0b77Gm"

INPUT_TABLES = {
    "NO.1": ("tblwprxmaP5RbqLh", "19880706298", "part1"),
    "NO.2": ("tblo2MywMahv2Hvj", "18870501682", "part1"),
    "NO.3": ("tblYBuibbvy5xagN", "13507954932", "part2"),
    "NO.4": ("tbl1gJI05ak6jE60", "13979596413", "part2"),
    "NO.5": ("tbloJ8vmQsKRWVV9", "18324147191", "part2"),
}


def lark_record_list(table_id, *, view_id=None, fields=()):
    args = [
        LARK_CLI,
        "base",
        "+record-list",
        "--base-token",
        BASE_TOKEN,
        "--table-id",
        table_id,
        "--limit",
        "200",
        "--format",
        "json",
    ]
    if view_id:
        args.extend(["--view-id", view_id])
    for field in fields:
        args.extend(["--field-id", field])
    proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    payload = json.loads(proc.stdout or proc.stderr)
    if proc.returncode or not payload.get("ok"):
        raise RuntimeError(json.dumps(payload, ensure_ascii=False))
    return payload["data"]


def unwrap(value):
    return value[0] if isinstance(value, list) and value else value


def main():
    answer_data = lark_record_list(
        ANSWER_TABLE_ID,
        view_id=EMPTY_SHARE_VIEW_ID,
        fields=("探针单值编码", "抓取轮次", "AI平台", "分享对话链接"),
    )
    fields = answer_data["fields"]
    empty_records = []
    for record_id, row in zip(answer_data["record_id_list"], answer_data["data"]):
        item = dict(zip(fields, row))
        platform = unwrap(item.get("AI平台"))
        share_url = unwrap(item.get("分享对话链接"))
        if platform == "DeepSeek移动端" and not share_url:
            empty_records.append({
                "answer_record_id": record_id,
                "round": unwrap(item.get("抓取轮次")),
                "code": unwrap(item.get("探针单值编码")),
            })

    code_rows = {}
    for round_label, (table_id, _, _) in INPUT_TABLES.items():
        input_data = lark_record_list(table_id, fields=("探针单值编码",))
        code_rows[round_label] = {
            unwrap(row[0]): index
            for index, row in enumerate(input_data["data"], start=1)
            if row
        }

    split = {"part1": [], "part2": []}
    unresolved = []
    for item in empty_records:
        config = INPUT_TABLES.get(item["round"])
        row_number = code_rows.get(item["round"], {}).get(item["code"])
        if not config or row_number is None:
            unresolved.append(item)
            continue
        table_id, account, part = config
        split[part].append({
            **item,
            "table": table_id,
            "account": account,
            "row": row_number,
        })

    for tasks in split.values():
        tasks.sort(key=lambda item: (item["round"], item["row"], item["answer_record_id"]))

    root = Path(__file__).resolve().parents[1]
    for part, tasks in split.items():
        path = root / f"deepseek_gapfill_tasks_{part}.json"
        path.write_text(json.dumps(tasks, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"{part}: {len(tasks)} -> {path}")
    print(f"total: {sum(map(len, split.values()))}")
    if unresolved:
        raise RuntimeError(f"Unresolved records: {json.dumps(unresolved, ensure_ascii=False)}")


if __name__ == "__main__":
    main()
