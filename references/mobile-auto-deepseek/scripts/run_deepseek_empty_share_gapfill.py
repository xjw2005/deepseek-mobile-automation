"""Recollect DeepSeek rows and update the existing empty-share answer records."""

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mobile_auto_deepseek.feishu_base import (
    ANSWER_WRITEBACK_FIELDS,
    build_feishu_writeback_rows_for_result,
    run_json_command_with_payload,
)


PYTHON = r"C:\Users\12909\AppData\Local\Programs\Python\Python313\python.exe"
WORKDIR = Path(r"C:\EngineeringProjects\deepseek-mobile-automation\references\mobile-auto-deepseek")
ADB = r"C:\APP\platform-tools\adb.exe"
LARK_CLI = r"C:\Users\12909\AppData\Local\Microsoft\WinGet\Packages\OpenJS.NodeJS.LTS_Microsoft.Winget.Source_8wekyb3d8bbwe\node-v24.18.0-win-x64\lark-cli.cmd"
BASE_TOKEN = "IecGb4gAaaZnCcsKpH5c2MTinle"
ANSWER_TABLE_ID = "tbl7aC0XVp1F8eVQ"
SOURCE_TABLE_ID = "tblQXEdYX87oVClE"
SHARE_PREFIX = "https://chat.deepseek.com/share/"
RETRY_PER_TASK = 1


def log(message, log_file):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}"
    print(line, flush=True)
    with log_file.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def save_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def ensure_device_online(serial, log_file):
    for attempt in range(1, 4):
        proc = subprocess.run([ADB, "devices"], capture_output=True, text=True)
        if any(serial in line and line.strip().endswith("device") for line in proc.stdout.splitlines()):
            return True
        log(f"WARN device {serial} offline; reconnect {attempt}/3", log_file)
        subprocess.run([ADB, "connect", serial], capture_output=True)
        time.sleep(10)
    return False


def extract_success(output_path):
    try:
        payload = json.loads(output_path.read_text(encoding="utf-8"))
        session = payload["sessions"][0]
        result = session["results"][0]
    except (FileNotFoundError, json.JSONDecodeError, KeyError, IndexError):
        return None
    extraction = result.get("sourceExtraction") or {}
    if (
        result.get("status") == "success"
        and (result.get("answer") or "").strip()
        and (result.get("answerShareUrl") or "").startswith(SHARE_PREFIX)
        and extraction.get("status") == "success"
        and extraction.get("feishuWriteOk") is not False
    ):
        return session, result
    return None


def invoke_runner(task, serial, output_path):
    args = [
        PYTHON,
        "-m",
        "mobile_auto_deepseek.runner",
        "--base-token",
        BASE_TOKEN,
        "--table-id",
        task["table"],
        "--answer-table-id",
        ANSWER_TABLE_ID,
        "--source-table-id",
        SOURCE_TABLE_ID,
        "--base-start",
        str(task["row"]),
        "--base-end",
        str(task["row"]),
        "--capture-round",
        task["round"],
        "--platform",
        "DeepSeek",
        "--collect-account",
        task["account"],
        "--serial",
        serial,
        "--adb",
        ADB,
        "--lark-cli",
        LARK_CLI,
        "--extract-sources",
        "--link-only",
        "--cdp-url",
        "http://127.0.0.1:9222",
        "--output",
        str(output_path),
    ]
    return subprocess.run(args, cwd=WORKDIR).returncode


def update_existing_answer(task, session, result):
    rows = build_feishu_writeback_rows_for_result(session, result, task["account"], task["round"])["answerRows"]
    if len(rows) != 1:
        raise RuntimeError("Expected exactly one answer row")
    patch = dict(zip(ANSWER_WRITEBACK_FIELDS, rows[0]))
    return run_json_command_with_payload(
        LARK_CLI,
        [
            "base",
            "+record-batch-update",
            "--base-token",
            BASE_TOKEN,
            "--table-id",
            ANSWER_TABLE_ID,
        ],
        {"record_id_list": [task["answer_record_id"]], "patch": patch},
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--serial", required=True)
    parser.add_argument("--tasks-file", required=True, type=Path)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--max-tasks", type=int, default=0)
    args = parser.parse_args()

    tasks = json.loads(args.tasks_file.read_text(encoding="utf-8"))
    log_file = WORKDIR / f"run_deepseek_empty_share_{args.tag}.log"
    checkpoint_file = WORKDIR / f"run_deepseek_empty_share_{args.tag}_checkpoint.json"
    results_dir = WORKDIR / f"results_empty_share_{args.tag}"
    results_dir.mkdir(exist_ok=True)
    checkpoint = load_json(checkpoint_file, {"done": [], "failed": []})
    checkpoint["failed"] = []
    save_json(checkpoint_file, checkpoint)
    processed = 0

    log(f"START serial={args.serial} tasks={len(tasks)} done={len(checkpoint['done'])}", log_file)
    for task in tasks:
        key = task["answer_record_id"]
        if key in checkpoint["done"]:
            continue
        if args.max_tasks and processed >= args.max_tasks:
            break
        processed += 1
        if not ensure_device_online(args.serial, log_file):
            sys.exit(1)

        output_path = results_dir / f"{task['round']}-{task['row']:03d}-{key}.json"
        captured = None
        for attempt in range(RETRY_PER_TASK + 1):
            log(f"RUN {key} {task['round']} row={task['row']} attempt={attempt + 1}", log_file)
            exit_code = invoke_runner(task, args.serial, output_path)
            captured = extract_success(output_path)
            if exit_code == 0 and captured:
                break
            log(f"CAPTURE_FAIL {key} exit={exit_code}", log_file)
        if not captured:
            checkpoint["failed"].append(key)
            save_json(checkpoint_file, checkpoint)
            continue

        try:
            update_existing_answer(task, *captured)
        except Exception as exc:
            log(f"UPDATE_FAIL {key}: {exc}", log_file)
            checkpoint["failed"].append(key)
            save_json(checkpoint_file, checkpoint)
            continue

        checkpoint["done"].append(key)
        save_json(checkpoint_file, checkpoint)
        log(f"DONE {key} url={captured[1]['answerShareUrl']}", log_file)

    log(f"END done={len(checkpoint['done'])}/{len(tasks)} failed={len(checkpoint['failed'])}", log_file)
    if checkpoint["failed"]:
        sys.exit(2)


if __name__ == "__main__":
    main()
