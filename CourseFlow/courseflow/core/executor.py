"""在独立运行目录中执行经过确认的复制计划。"""

import json
import os
import shutil
import stat
import tempfile
import uuid
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

from courseflow.core.manifest import _publish_new, _run_status, _write_run_manifest
from courseflow.core.models import ExecutionRecord, Plan, PlanItem, RunResult
from courseflow.core.planner import (
    _SourceChanged, _UnsafePath, _canonical_root, _check_roots, _check_source, _guard_directory, _open_regular,
    _open_source, _sha256, validate_plan,
)
from courseflow.core.scanner import _directory_attributes, _is_link


class ExecutionError(ValueError):
    """执行无法启动或未能持久化。中断时保留已创建的运行目录。"""


class _ItemFailure(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _source_error(exc: Exception) -> _ItemFailure:
    if isinstance(exc, _UnsafePath):
        return _ItemFailure("SOURCE_UNSAFE", str(exc))
    if isinstance(exc, _SourceChanged):
        return _ItemFailure("SOURCE_CHANGED", str(exc))
    if isinstance(exc, FileNotFoundError):
        return _ItemFailure("SOURCE_MISSING", f"源文件或所在目录已不存在（{exc}）")
    return _ItemFailure("SOURCE_UNREADABLE", f"无法读取源文件（{exc}）")


@contextmanager
def _source_for_execution(item: PlanItem) -> Iterator[BinaryIO]:
    with ExitStack() as stack:
        try:
            stream = stack.enter_context(_open_source(item.file))
        except (OSError, _SourceChanged, _UnsafePath) as exc:
            raise _source_error(exc) from exc
        yield stream


def _verify_source(item: PlanItem, stream: BinaryIO) -> None:
    try:
        stream.seek(0)
        digest = _sha256(stream)
        _check_source(item.file, stream)
        if digest != item.source_sha256:
            raise _SourceChanged("源文件 SHA-256 与预览不一致")
    except (OSError, _SourceChanged, _UnsafePath) as exc:
        raise _source_error(exc) from exc


def _target_is_free(target: Path) -> None:
    with os.scandir(target.parent) as entries:
        if any(entry.name.casefold() == target.name.casefold() for entry in entries):
            raise _ItemFailure("TARGET_EXISTS", f"预览目标已被占用，请重新预览 · {target}")


def _check_staged_identity(path: Path, original: os.stat_result) -> None:
    if os.name == "nt" and any(_directory_attributes(path)):
        raise _ItemFailure("TARGET_CHANGED", f"校验后的副本发生变化 · {path}")
    current = path.lstat()
    if (not stat.S_ISREG(current.st_mode) or _is_link(current)
            or (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns)
            != (original.st_dev, original.st_ino, original.st_size, original.st_mtime_ns)):
        raise _ItemFailure("TARGET_CHANGED", f"校验后的副本发生变化 · {path}")


def _copy(item: PlanItem, target: Path, source: BinaryIO) -> str:
    with _guard_directory(target.parent, create=True):
        _target_is_free(target)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w+b", dir=target.parent, prefix=".courseflow-",
                                             suffix=".tmp", delete=False) as staged:
                temporary = Path(staged.name)
                shutil.copyfileobj(source, staged)
                staged.flush()
                os.fsync(staged.fileno())
                _verify_source(item, source)
                staged.seek(0)
                digest = _sha256(staged)
                if digest != item.source_sha256:
                    raise _ItemFailure("COPY_MISMATCH", "暂存文件 SHA-256 与预览不一致")
                staged_info = os.fstat(staged.fileno())

            # 再查占用便于诊断，原子提交仍独立保证同名文件不被覆盖。
            _check_staged_identity(temporary, staged_info)
            _target_is_free(target)
            try:
                _publish_new(temporary, target)
            except FileExistsError as exc:
                raise _ItemFailure("TARGET_EXISTS", f"提交时目标已被占用，请重新预览 · {target}") from exc
            _check_staged_identity(target, staged_info)
            return digest
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def _verify_duplicate(item: PlanItem, target: Path, source: BinaryIO) -> str:
    _verify_source(item, source)
    try:
        with _guard_directory(target.parent), _open_regular(target) as stream:
            digest = _sha256(stream)
    except (OSError, _UnsafePath) as exc:
        raise _ItemFailure("DUPLICATE_TARGET_UNAVAILABLE", f"无法核验重复项的目标（{exc}）") from exc
    if digest != item.source_sha256:
        raise _ItemFailure("DUPLICATE_TARGET_CHANGED", f"重复项对应的目标校验值已变化 · {target}")
    return digest


def _execute_item(item: PlanItem, materials: Path, completed: dict, cancelled: bool) -> ExecutionRecord:
    digest = error_code = error_message = None
    if item.action == "skip_user":
        status = "skipped_user"
    elif item.action == "hold_review":
        status = "held_review"
    elif cancelled:
        status = "cancelled"
    else:
        target = materials.joinpath(*item.target_relative_path.parts)
        try:
            if item.action == "skip_duplicate":
                primary = completed.get(item.duplicate_of)
                if primary is None or primary.status != "copied":
                    raise _ItemFailure("DUPLICATE_TARGET_UNAVAILABLE", "重复项引用的原项未成功复制")
                with _source_for_execution(item) as source:
                    digest = _verify_duplicate(item, target, source)
                status = "skipped_duplicate"
            else:
                with _source_for_execution(item) as source:
                    digest = _copy(item, target, source)
                status = "copied"
        except (_ItemFailure, _UnsafePath, OSError) as exc:
            status = "failed"
            digest = None
            error_code = "COPY_FAILED"
            if isinstance(exc, _ItemFailure):
                error_code = exc.code
            elif isinstance(exc, _UnsafePath):
                error_code = "TARGET_UNSAFE"
            error_message = str(exc)
    return ExecutionRecord(item, status, datetime.now(UTC), digest, error_code, error_message)


def _write_log(stream, **event) -> None:
    stream.write(json.dumps(event, ensure_ascii=False) + "\n")
    stream.flush()


def _execute_run(plan: Plan, run_dir: Path, on_progress, should_cancel) -> RunResult:
    run_id = run_dir.name
    materials = run_dir / "materials"
    rows: list[ExecutionRecord | None] = [None] * len(plan.items)
    completed = {}
    records = []
    cancelled = False
    with _guard_directory(materials, create=True):
        _write_run_manifest(run_dir, run_id, plan, "running", rows, initial=True)
        with (run_dir / "run.log").open("x", encoding="utf-8", newline="\n") as log:
            _write_log(log, timestamp=datetime.now(UTC).isoformat(), event="started", run_id=run_id,
                       plan_id=plan.plan_id, items=len(rows))
            for index, item in enumerate(plan.items):
                if not cancelled and should_cancel is not None:
                    try:
                        cancelled = should_cancel()
                    except Exception as exc:
                        raise ExecutionError(f"取消回调失败，运行已中断 · {run_dir}（{exc}）") from exc
                record = _execute_item(item, materials, completed, cancelled)
                rows[index] = record
                _write_run_manifest(run_dir, run_id, plan, "running", rows)
                completed[item.file.relative_path] = record
                records.append(record)
                _write_log(log, timestamp=record.finished_at.isoformat(), event=record.status,
                           source=item.file.relative_path.as_posix(),
                           target=item.target_relative_path.as_posix() if item.target_relative_path else None,
                           sha256=record.target_sha256, error_code=record.error_code, error=record.error_message)
                if on_progress is not None:
                    try:
                        on_progress(record)
                    except Exception as exc:
                        raise ExecutionError(f"进度回调失败，运行已中断 · {run_dir}（{exc}）") from exc
            terminal = tuple(records)
            status = _run_status(terminal)
            _write_run_manifest(run_dir, run_id, plan, status, rows)
            _write_log(log, timestamp=datetime.now(UTC).isoformat(), event=status, run_id=run_id)
    return RunResult(run_id, run_dir, plan, status, terminal)


def execute(plan: Plan, on_progress: Callable[[ExecutionRecord], None] | None = None,
            should_cancel: Callable[[], bool] | None = None) -> RunResult:
    """按原计划复制并持久化逐项结果。调用方负责取得用户确认。"""
    issues = validate_plan(plan)
    if issues:
        issue = issues[0]
        raise ExecutionError(f"计划无效 · {issue.relative_path or '全局'}（{issue.message}）")
    run_dir = None
    try:
        output = _canonical_root(plan.output_root, allow_missing=True)
        source = _canonical_root(plan.source_root, allow_missing=True)
        _check_roots(source, output)
        if source != plan.source_root or output != plan.output_root:
            raise _UnsafePath("源或输出根已发生变化，请重新预览")
        with _guard_directory(output, create=True):
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
            candidate = output / f"run_{stamp}_{uuid.uuid4().hex[:12]}"
            candidate.mkdir()
            run_dir = candidate
            return _execute_run(plan, run_dir, on_progress, should_cancel)
    except (OSError, _UnsafePath) as exc:
        if run_dir is None:
            raise ExecutionError(f"无法安全启动执行（{exc}）") from exc
        raise ExecutionError(f"运行已中断 · {run_dir}（{exc}）。已提交文件可能尚未写入最后一版清单。") from exc
