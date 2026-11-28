"""CourseFlow 命令行入口。"""

import argparse
import signal
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

from courseflow.config import RulesError, load_rules
from courseflow.core.classifier import classify
from courseflow.core.executor import ExecutionError, execute
from courseflow.core.manifest import ManifestError, load_decisions, load_plan, save_plan
from courseflow.core.models import ExecutionRecord, Plan, ScanNotice, ScanSnapshot
from courseflow.core.planner import PlanError, _UnsafePath, _canonical_root, _check_roots, build_plan
from courseflow.core.scanner import ScanError, scan


PROJECT_ROOT = Path(__file__).resolve().parent
_UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _scan_command(args: argparse.Namespace) -> int:
    rules = load_rules(args.rules)
    excluded = []
    if args.output is not None:
        excluded.append(args.output)
    if sys.prefix != sys.base_prefix:
        excluded.append(Path(sys.prefix))
    options = rules.scan_options(PROJECT_ROOT, tuple(excluded), recursive=args.recursive)
    counts = Counter()
    for item in scan(args.source, options):
        if isinstance(item, ScanNotice):
            if item.kind == "error":
                counts["scan_errors"] += 1
            elif item.entry_kind == "directory":
                counts["pruned_dirs"] += 1
            elif item.entry_kind == "file":
                counts["filtered_files"] += 1
            else:
                counts["filtered_unknown"] += 1
            label = "扫描错误" if item.kind == "error" else "已过滤"
            print(f"[{label}] {item.relative_path}（{item.code}）{item.message}")
            continue

        result = classify(item, rules)
        counts[result.status] += 1
        course = rules.courses[result.course_id].label if result.course_id else "未识别课程"
        unit = "未识别章节"
        if result.unit_number is not None:
            unit_suffix = "章" if rules.chapter_mode == "chapter" else "周"
            unit = f"第{result.unit_number:02d}{unit_suffix}"
        material_type = result.material_type or "待确认类型"
        modified = _UNIX_EPOCH + timedelta(seconds=item.mtime_ns // 10**9)
        label = "待确认" if result.status == "needs_review" else "就绪"
        print(f"[{label}] {item.relative_path} | {course} / {unit} / {material_type}")
        print(f"  大小 {item.size_bytes} 字节 | 扩展名 {item.suffix or '无'}"
              f" | 修改时间 {modified.isoformat(timespec='seconds')}"
              f" | 文件名日期 {result.explicit_date or '无'}")
        for evidence in result.evidence:
            print(f"  {evidence.code}  {evidence.detail}")

    scanned = counts["ready"] + counts["needs_review"]
    print(f"扫描文件 {scanned}（就绪 {counts['ready']}，待确认 {counts['needs_review']}），"
          f"过滤文件 {counts['filtered_files']}，剪枝目录 {counts['pruned_dirs']}，"
          f"过滤未知项 {counts['filtered_unknown']}，扫描错误 {counts['scan_errors']}。")
    return int(counts["scan_errors"] > 0)


def _print_plan(plan: Plan) -> None:
    labels = {"copy": "拟复制", "skip_user": "用户跳过", "skip_duplicate": "判重", "hold_review": "待确认留置"}
    counts = Counter()
    print(f"预览计划 {plan.plan_id} | 输出根 {plan.output_root}")
    for notice in plan.scan_notices:
        print(f"[{'扫描错误' if notice.kind == 'error' else '已过滤'}] "
              f"{notice.relative_path}（{notice.code}）{notice.message}")
    for item in plan.items:
        counts[item.action] += 1
        print(f"[{labels[item.action]}] {item.file.relative_path} -> {item.target_relative_path or '无目标'}")
        if item.duplicate_of is not None:
            print(f"  重复来源 {item.duplicate_of}")
        if item.source_sha256 is not None:
            print(f"  SHA-256 {item.source_sha256}")
        for evidence in item.effective_classification.evidence:
            print(f"  {evidence.code}  {evidence.detail}")
    print("预览汇总 · " + "，".join(f"{label} {counts[action]}" for action, label in labels.items()))


def _plan_command(args: argparse.Namespace) -> int:
    rules = load_rules(args.rules)
    try:
        source = _canonical_root(args.source)
        output = _canonical_root(args.output, allow_missing=True)
        _check_roots(source, output)
    except (OSError, _UnsafePath) as exc:
        raise PlanError(f"无法规划路径（{exc}）") from exc
    excluded = (Path(sys.prefix),) if sys.prefix != sys.base_prefix else ()
    options = rules.scan_options(PROJECT_ROOT, excluded, recursive=args.recursive)
    files, notices = [], []
    for entry in scan(source, options):
        if isinstance(entry, ScanNotice):
            notices.append(entry)
        else:
            files.append(entry)
    snapshot = ScanSnapshot(source, tuple(files), tuple(notices))
    decisions = load_decisions(args.decisions) if args.decisions else ()
    plan = build_plan(snapshot, (classify(file, rules) for file in files), decisions, output, rules)
    _print_plan(plan)
    if args.save_plan is not None:
        save_plan(args.save_plan, plan)
        print(f"已导出计划 · {args.save_plan}")
    return int(any(notice.kind == "error" for notice in notices))


def _print_progress(record: ExecutionRecord) -> None:
    message = f"[{record.status}] {record.item.file.relative_path}"
    if record.error_code:
        message += f"（{record.error_code}）{record.error_message}"
    print(message)


def _apply_command(args: argparse.Namespace) -> int:
    plan = load_plan(args.plan_file)
    if args.dry_run:
        _print_plan(plan)
        return 0
    cancelled = False

    def request_cancel(_signum, _frame):
        nonlocal cancelled
        cancelled = True

    previous = signal.signal(signal.SIGINT, request_cancel)
    try:
        result = execute(plan, on_progress=_print_progress, should_cancel=lambda: cancelled)
    finally:
        signal.signal(signal.SIGINT, previous)
    counts = Counter(record.status for record in result.records)
    print(f"运行目录 · {result.run_dir}")
    print(f"运行状态 · {result.status} · " + "，".join(f"{status} {count}" for status, count in sorted(counts.items())))
    return int(result.status != "completed")


def _add_scan_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--source", required=True, type=Path, help="源目录")
    parser.add_argument("--rules", type=Path, default=PROJECT_ROOT / "config/rules.json", help="规则 JSON")
    parser.add_argument("--no-recursive", dest="recursive", action="store_false", default=None,
                        help="仅扫描源目录这一层")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CourseFlow 课程资料整理助手")
    subcommands = parser.add_subparsers(dest="command", required=True)
    scan_parser = subcommands.add_parser("scan", help="只读扫描目录并显示分类证据")
    _add_scan_args(scan_parser)
    scan_parser.add_argument("--output", type=Path, help="需要排除的输出目录，自身不会被创建")
    scan_parser.set_defaults(handler=_scan_command, failure_label="扫描失败")

    plan_parser = subcommands.add_parser("plan", help="只读预览文件整理计划")
    _add_scan_args(plan_parser)
    plan_parser.add_argument("--output", required=True, type=Path, help="运行目录的独立输出根")
    plan_parser.add_argument("--decisions", type=Path, help="人工决策 JSON")
    plan_parser.add_argument("--save-plan", type=Path, help="显式导出预览 JSON 到新文件")
    plan_parser.set_defaults(handler=_plan_command, failure_label="规划失败")

    apply_parser = subcommands.add_parser("apply", help="验证或执行已保存的计划")
    apply_parser.add_argument("--plan-file", required=True, type=Path, help="已导出的预览 JSON")
    mode = apply_parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--yes", action="store_true", help="确认执行此计划")
    mode.add_argument("--dry-run", action="store_true", help="只校验并显示预览")
    apply_parser.set_defaults(handler=_apply_command, failure_label="执行失败")

    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except (RulesError, ScanError, PlanError, ManifestError, ExecutionError) as exc:
        print(f"{args.failure_label}：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
