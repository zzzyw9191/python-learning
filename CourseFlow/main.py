"""CourseFlow 命令行入口。"""

import argparse
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

from courseflow.config import RulesError, load_rules
from courseflow.core.classifier import classify
from courseflow.core.models import ScanNotice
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CourseFlow 课程资料整理助手")
    subcommands = parser.add_subparsers(dest="command", required=True)
    scan_parser = subcommands.add_parser("scan", help="只读扫描目录并显示分类证据")
    scan_parser.add_argument("--source", required=True, type=Path, help="源目录")
    scan_parser.add_argument("--rules", type=Path, default=PROJECT_ROOT / "config/rules.json", help="规则 JSON")
    scan_parser.add_argument("--output", type=Path, help="需要排除的输出目录，自身不会被创建")
    scan_parser.add_argument("--no-recursive", dest="recursive", action="store_false", default=None,
                             help="仅扫描源目录这一层")
    args = parser.parse_args(argv)
    try:
        return _scan_command(args)
    except (RulesError, ScanError) as exc:
        print(f"扫描失败：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
