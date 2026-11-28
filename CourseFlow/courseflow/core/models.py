"""Phase 0 共享数据契约。路径检查、规则匹配和文件操作由后续模块负责。"""

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from typing import Literal


@dataclass(frozen=True)
class ScanOptions:
    project_root: Path
    excluded_paths: tuple[Path, ...]
    recursive: bool
    excluded_dir_names: tuple[str, ...]
    ignored_name_prefixes: tuple[str, ...]
    ignored_suffixes: tuple[str, ...]
    allowed_suffixes: tuple[str, ...] | None


@dataclass(frozen=True)
class FileRecord:
    source_path: Path
    relative_path: PurePosixPath
    size_bytes: int
    mtime_ns: int
    suffix: str


@dataclass(frozen=True)
class ScanNotice:
    relative_path: PurePosixPath
    kind: Literal["filtered", "error"]
    entry_kind: Literal["file", "directory", "unknown"]
    code: str
    message: str


@dataclass(frozen=True)
class ScanSnapshot:
    root: Path
    files: tuple[FileRecord, ...]
    notices: tuple[ScanNotice, ...]


@dataclass(frozen=True)
class Evidence:
    field: Literal["course", "unit", "type", "date", "review"]
    code: str
    origin: Literal["filename", "parent", "suffix", "configured", "manual", "none"]
    detail: str


@dataclass(frozen=True)
class Classification:
    relative_path: PurePosixPath
    course_id: str | None
    unit_number: int | None
    material_type: str | None
    explicit_date: date | None
    status: Literal["ready", "needs_review"]
    evidence: tuple[Evidence, ...]


@dataclass(frozen=True)
class ReviewDecision:
    relative_path: PurePosixPath
    action: Literal["override", "approve_pending", "skip"]
    course_id: str | None = None
    unit_number: int | None = None
    material_type: str | None = None


@dataclass(frozen=True)
class PlanItem:
    file: FileRecord
    classification: Classification
    effective_classification: Classification
    decision: ReviewDecision | None
    action: Literal["copy", "skip_user", "skip_duplicate", "hold_review"]
    target_relative_path: PurePosixPath | None
    source_sha256: str | None
    duplicate_of: PurePosixPath | None = None


@dataclass(frozen=True)
class Plan:
    plan_id: str
    source_root: Path
    output_root: Path
    rules_json: str
    scan_notices: tuple[ScanNotice, ...]
    items: tuple[PlanItem, ...]


@dataclass(frozen=True)
class PlanIssue:
    code: str
    message: str
    relative_path: PurePosixPath | None = None


@dataclass(frozen=True)
class ExecutionRecord:
    item: PlanItem
    status: Literal[
        "copied", "failed", "skipped_user", "skipped_duplicate",
        "held_review", "cancelled",
    ]
    finished_at: datetime
    target_sha256: str | None = None
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class RunResult:
    run_id: str
    run_dir: Path
    plan: Plan
    status: Literal["completed", "partial_failure", "cancelled"]
    records: tuple[ExecutionRecord, ...]


@dataclass(frozen=True)
class CoverageCell:
    course_id: str
    unit_number: int
    material_type: str
    file_count: int


@dataclass(frozen=True)
class Statistics:
    # 汇总键在 ARCHITECTURE.md 定义，值始终为非负整数。
    counts: dict[str, int]
    by_course: dict[str, int]
    by_type: dict[str, int]
    coverage: tuple[CoverageCell, ...]


@dataclass(frozen=True)
class LibraryEntry:
    run_id: str
    target_relative_path: PurePosixPath
    classification: Classification
    size_bytes: int
    suffix: str


@dataclass(frozen=True)
class SearchQuery:
    keyword: str = ""
    course_id: str | None = None
    unit_number: int | None = None
    material_type: str | None = None
    suffix: str | None = None
    include_pending: bool = True
