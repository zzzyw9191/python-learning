"""从扫描快照生成只读计划，并校验计划中的路径和动作。"""

import hashlib
import os
import re
import stat
import uuid
from collections.abc import Iterable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from datetime import date
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from courseflow.config import RulesConfig, RulesError, _component, _parse_rules
from courseflow.core.models import (
    Classification, Evidence, FileRecord, Plan, PlanIssue, PlanItem, ReviewDecision, ScanSnapshot,
)
from courseflow.core.scanner import _directory_attributes, _is_link

if os.name == "nt":
    import _winapi
    import msvcrt

    _FILE_LIST_DIRECTORY = 0x0001
    _FILE_SHARE_READ = 0x0001
    _FILE_SHARE_WRITE = 0x0002
    _FILE_SHARE_DELETE = 0x0004
    _OPEN_REPARSE_POINT = 0x00200000
    _BACKUP_SEMANTICS = 0x02000000


class PlanError(ValueError):
    """扫描快照、人工决策或计划无效。"""


class _UnsafePath(ValueError):
    pass


class _SourceChanged(ValueError):
    pass


def _absolute_path(path: Path) -> Path:
    if not isinstance(path, Path) or not path.is_absolute():
        raise _UnsafePath(f"需要绝对路径 · {path}")
    if os.name == "nt" and str(path).startswith(("\\\\.\\", "\\\\?\\")):
        raise _UnsafePath(f"不允许设备命名空间路径 · {path}")
    for part in path.parts[1:]:
        _path_component(part)
    return path


def _path_component(value: str) -> None:
    try:
        _component(value, "路径")
    except RulesError as exc:
        raise _UnsafePath(f"非法路径组件 · {value!r}") from exc


def _relative_path(path: PurePosixPath) -> PurePosixPath:
    if not isinstance(path, PurePosixPath) or path.is_absolute() or not path.parts:
        raise _UnsafePath(f"需要非空的 POSIX 相对路径 · {path}")
    for part in path.parts:
        _path_component(part)
    return path


def _check_directory(directory: Path) -> None:
    is_directory, is_reparse = _directory_attributes(directory)
    if is_reparse or not is_directory:
        raise _UnsafePath(f"路径必须经过普通目录，拒绝链接和重解析点 · {directory}")


@contextmanager
def _guard_directory(path: Path, *, create: bool = False, allow_missing: bool = False) -> Iterator[None]:
    """逐层检查目录。在 Windows 持有目录句柄，禁止并发重命名或删除。"""
    _absolute_path(path)
    with ExitStack() as handles:
        for directory in (*reversed(path.parents), path):
            try:
                _check_directory(directory)
            except FileNotFoundError:
                if allow_missing:
                    break
                if not create:
                    raise
                directory.mkdir(exist_ok=True)
            if os.name == "nt" and directory != Path(directory.anchor):
                # 同目录提交需要共享写权限，排除 FILE_SHARE_DELETE 保护目录本身。
                handle = _winapi.CreateFile(
                    str(directory), _FILE_LIST_DIRECTORY, _FILE_SHARE_READ | _FILE_SHARE_WRITE,
                    0, _winapi.OPEN_EXISTING, _BACKUP_SEMANTICS | _OPEN_REPARSE_POINT, 0,
                )
                handles.callback(_winapi.CloseHandle, handle)
            _check_directory(directory)
        yield


def _canonical_root(path: Path, *, allow_missing: bool = False) -> Path:
    path = path.absolute()
    with _guard_directory(path, allow_missing=allow_missing):
        return _absolute_path(path.resolve(strict=not allow_missing))


def _check_roots(source: Path, output: Path) -> None:
    _absolute_path(source)
    _absolute_path(output)
    if output.is_relative_to(source):
        raise _UnsafePath("输出根必须位于源目录之外，且不能与源目录相同")


@contextmanager
def _open_regular(path: Path, *, allow_replace: bool = False) -> Iterator[BinaryIO]:
    """在已检查的父目录中打开普通文件，拒绝跟随末尾链接。"""
    if os.name == "nt" and any(_directory_attributes(path)):
        raise _UnsafePath(f"拒绝读取链接、重解析点或非普通文件 · {path}")
    info = path.lstat()
    if _is_link(info) or not stat.S_ISREG(info.st_mode):
        raise _UnsafePath(f"拒绝读取链接、重解析点或非普通文件 · {path}")
    if os.name == "nt":
        share = _FILE_SHARE_READ | (_FILE_SHARE_DELETE if allow_replace else 0)
        handle = _winapi.CreateFile(str(path), _winapi.GENERIC_READ, share, 0,
                                    _winapi.OPEN_EXISTING, _OPEN_REPARSE_POINT, 0)
        try:
            fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
        except OSError:
            _winapi.CloseHandle(handle)
            raise
    else:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(fd, "rb") as stream:
        opened = os.fstat(stream.fileno())
        if (not stat.S_ISREG(opened.st_mode) or _is_link(opened)
                or (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino)
                or (os.name == "nt" and _directory_attributes(path)[1])):
            raise _UnsafePath(f"文件已替换或不是普通文件 · {path}")
        yield stream


def _check_source(file: FileRecord, stream: BinaryIO) -> None:
    opened = os.fstat(stream.fileno())
    current = file.source_path.lstat()
    if (not stat.S_ISREG(current.st_mode) or _is_link(current)
            or (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino)
            or (current.st_size, current.st_mtime_ns) != (file.size_bytes, file.mtime_ns)
            or (opened.st_size, opened.st_mtime_ns) != (file.size_bytes, file.mtime_ns)):
        raise _SourceChanged(f"源文件与扫描记录不一致 · {file.relative_path}")


@contextmanager
def _open_source(file: FileRecord) -> Iterator[BinaryIO]:
    with _guard_directory(file.source_path.parent), _open_regular(file.source_path) as stream:
        _check_source(file, stream)
        yield stream


def _sha256(stream: BinaryIO) -> str:
    return hashlib.file_digest(stream, "sha256").hexdigest()


def _valid_digest(value: str | None) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _key(path: PurePosixPath) -> tuple[str, ...]:
    return tuple(part.casefold() for part in path.parts)


def _source_order(file: FileRecord) -> tuple[str, str]:
    path = file.relative_path.as_posix()
    return path.casefold(), path


def _file_keys[T: (FileRecord, Classification, ReviewDecision)](
    entries: Iterable[T], field: str,
) -> dict[PurePosixPath, T]:
    indexed = {}
    for entry in entries:
        path = _relative_path(entry.relative_path)
        if path in indexed:
            raise PlanError(f"{field}中出现重复源路径 · {path}")
        indexed[path] = entry
    return indexed


def _validate_classification(result: Classification, rules: RulesConfig) -> None:
    if result.course_id is not None and result.course_id not in rules.courses:
        raise PlanError("分类引用了未配置的课程")
    unit = result.unit_number
    if unit is not None and (type(unit) is not int or not 1 <= unit <= 99):
        raise PlanError("分类编号必须是 1–99 的整数或空值")
    if (result.material_type not in (None, "其他资料")
            and result.material_type not in rules.type_keywords):
        raise PlanError("分类引用了未配置的资料类型")
    if result.explicit_date is not None and type(result.explicit_date) is not date:
        raise PlanError("分类日期必须是日期或空值")
    if result.status not in ("ready", "needs_review"):
        raise PlanError("未知分类状态")
    if result.status == "ready" and (result.course_id is None or result.material_type is None):
        raise PlanError("就绪分类必须有课程和资料类型")
    if not isinstance(result.evidence, tuple) or any(
        not isinstance(entry, Evidence) or entry.field not in ("course", "unit", "type", "date", "review")
        or entry.origin not in ("filename", "parent", "suffix", "configured", "manual", "none")
        or not isinstance(entry.code, str) or not entry.code or not isinstance(entry.detail, str)
        for entry in result.evidence
    ):
        raise PlanError("分类证据字段无效")


def _candidate(file: FileRecord, result: Classification, decision: ReviewDecision | None,
               source: Path, rules: RulesConfig) -> PlanItem:
    path = _relative_path(file.relative_path)
    absolute = _absolute_path(file.source_path)
    if not absolute.is_relative_to(source) or absolute.relative_to(source).parts != path.parts:
        raise PlanError("源绝对路径与源根及相对路径不一致")
    if (type(file.size_bytes) is not int or file.size_bytes < 0 or type(file.mtime_ns) is not int
            or file.suffix != path.suffix.lower()):
        raise PlanError("文件大小、修改时间或扩展名无效")
    if result.relative_path != path or (decision is not None and decision.relative_path != path):
        raise PlanError("分类或人工决策与源文件不对应")
    _validate_classification(result, rules)
    effective = result
    if decision is not None:
        if decision.action == "override":
            effective = replace(
                result, course_id=decision.course_id, unit_number=decision.unit_number,
                material_type=decision.material_type, status="ready",
                evidence=(*result.evidence, Evidence("review", "REVIEW_OVERRIDE", "manual", "采用人工修正的分类")),
            )
            _validate_classification(effective, rules)
        else:
            if (decision.course_id, decision.unit_number, decision.material_type) != (None, None, None):
                raise PlanError("只有人工修正可填写课程、编号和资料类型")
            if decision.action == "skip":
                effective = replace(result, evidence=(
                    *result.evidence, Evidence("review", "REVIEW_SKIP", "manual", "用户选择跳过"),
                ))
                return PlanItem(file, result, effective, decision, "skip_user", None, None)
            if decision.action != "approve_pending" or result.status != "needs_review":
                raise PlanError("只有待确认分类可以批准进入待确认区")
            effective = replace(result, evidence=(
                *result.evidence, Evidence("review", "REVIEW_APPROVE_PENDING", "manual", "用户批准复制到待确认区"),
            ))

    if effective.status == "needs_review" and decision is None:
        return PlanItem(file, result, effective, decision, "hold_review", None, None)

    course = "未识别课程" if effective.course_id is None else rules.courses[effective.course_id].label
    if effective.status == "needs_review":
        target = PurePosixPath("待确认", course, path.name)
    else:
        unit = "未识别章节"
        if effective.unit_number is not None:
            unit = f"第{effective.unit_number:02d}{'章' if rules.chapter_mode == 'chapter' else '周'}"
        target = PurePosixPath(course, unit, effective.material_type, path.name)
    return PlanItem(file, result, effective, decision, "copy", _relative_path(target), None)


def _allocate(items: list[PlanItem]) -> tuple[PlanItem, ...]:
    natural_keys = {_key(item.target_relative_path) for item in items if item.target_relative_path is not None}
    assigned = set()
    groups = {}
    next_suffix = {}
    allocated = []
    for item in items:
        natural = item.target_relative_path
        if natural is None:
            allocated.append(item)
            continue
        group_key = _key(natural)
        contents = groups.setdefault(group_key, {})
        identity = (item.file.size_bytes, item.source_sha256)
        if identity in contents:
            first = contents[identity]
            allocated.append(replace(item, action="skip_duplicate", target_relative_path=first.target_relative_path,
                                     duplicate_of=first.file.relative_path))
            continue
        target = natural
        if group_key in assigned:
            number = next_suffix.get(group_key, 2)
            while True:
                target = natural.with_name(f"{natural.stem}__{number}{natural.suffix}")
                number += 1
                if _key(target) not in assigned and _key(target) not in natural_keys:
                    break
            next_suffix[group_key] = number
        _relative_path(target)
        assigned.add(_key(target))
        item = replace(item, target_relative_path=target)
        contents[identity] = item
        allocated.append(item)
    return tuple(allocated)


def build_plan(scan: ScanSnapshot, classifications: Iterable[Classification], decisions: Iterable[ReviewDecision],
               output_root: Path, rules: RulesConfig) -> Plan:
    """规划稳定的相对目标并对拟复制源计算 SHA-256。"""
    try:
        source = _canonical_root(scan.root)
        output = _canonical_root(output_root, allow_missing=True)
        _check_roots(source, output)
        files = _file_keys(scan.files, "扫描快照")
        results = _file_keys(classifications, "分类")
        actions = _file_keys(decisions, "人工决策")
        if results.keys() != files.keys() or actions.keys() - files.keys():
            raise PlanError("分类必须与扫描记录一一对应，人工决策必须属于本次扫描")
        candidates = []
        for file in sorted(files.values(), key=_source_order):
            path = file.relative_path
            try:
                item = _candidate(file, results[path], actions.get(path), source, rules)
                if item.action == "copy":
                    with _open_source(file) as stream:
                        digest = _sha256(stream)
                        _check_source(file, stream)
                    item = replace(item, source_sha256=digest)
            except (OSError, PlanError, _UnsafePath, _SourceChanged) as exc:
                raise PlanError(f"无法规划 {path}（{exc}）") from exc
            candidates.append(item)
        plan = Plan(uuid.uuid4().hex, source, output, rules.rules_json, scan.notices, _allocate(candidates))
        issues = validate_plan(plan)
        if issues:
            raise PlanError(issues[0].message)
        return plan
    except (OSError, _UnsafePath) as exc:
        raise PlanError(f"无法规划路径（{exc}）") from exc


def validate_plan(plan: Plan) -> tuple[PlanIssue, ...]:
    """仅校验结构及边界，不读取源或输出，迁移后的清单可复用。"""
    current = None
    try:
        _path_component(plan.plan_id)
        _check_roots(plan.source_root, plan.output_root)
        rules = _parse_rules(plan.rules_json)
        for notice in plan.scan_notices:
            _relative_path(notice.relative_path)
            if (notice.kind not in ("filtered", "error") or notice.entry_kind not in ("file", "directory", "unknown")
                    or not isinstance(notice.code, str) or not notice.code or not isinstance(notice.message, str)):
                raise PlanError("扫描诊断字段无效")
        files = _file_keys((item.file for item in plan.items), "计划")
        if tuple(files.values()) != tuple(sorted(files.values(), key=_source_order)):
            raise PlanError("计划未按源路径的稳定顺序排列")
        candidates = []
        for item in plan.items:
            current = item.file.relative_path
            if item.target_relative_path is not None:
                _relative_path(item.target_relative_path)
            candidate = _candidate(item.file, item.classification, item.decision, plan.source_root, rules)
            if candidate.action == "copy":
                if not _valid_digest(item.source_sha256):
                    raise PlanError("拟复制或判重项必须带有效的源 SHA-256")
                candidate = replace(candidate, source_sha256=item.source_sha256)
            candidates.append(candidate)
        current = None
        expected = _allocate(candidates)
    except (PlanError, RulesError, _UnsafePath, TypeError, AttributeError) as exc:
        return (PlanIssue("INVALID_PLAN", str(exc), current),)
    return tuple(PlanIssue("ITEM_MISMATCH", "计划动作、目标、人工修正或判重引用不一致", item.file.relative_path)
                 for item, derived in zip(plan.items, expected, strict=True) if item != derived)
