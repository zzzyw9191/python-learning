"""Phase 2 的 v1 预览 JSON 和运行清单读写。"""

import json
import os
import tempfile
from dataclasses import fields, is_dataclass
from datetime import date, datetime
from functools import cache
from pathlib import Path, PurePath, PurePosixPath
from types import UnionType
from typing import Literal, get_args, get_origin, get_type_hints

from courseflow.config import _ObjectPairs, _decode_objects
from courseflow.core.models import ExecutionRecord, Plan, PlanItem, ReviewDecision, RunResult, ScanNotice
from courseflow.core.planner import (
    _UnsafePath, _absolute_path, _guard_directory, _open_regular, _path_component, _relative_path, validate_plan,
)


class ManifestError(ValueError):
    """计划 JSON、人工决策或运行清单无法读写。"""


_COMMON_FIELDS = ("schema_version", "plan_id", "source_root", "output_root", "rules", "scan_notices")
_VERSION = 1


def _encode(value):
    if isinstance(value, PurePath):
        return value.as_posix()
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if is_dataclass(value):
        return {field.name: getattr(value, field.name) for field in fields(value)}
    raise TypeError(f"无法序列化 {type(value).__name__}")


def _object(value, field: str, keys) -> dict:
    if not isinstance(value, dict):
        raise ManifestError(f"{field} 应为 JSON 对象")
    missing = set(keys) - value.keys()
    unexpected = value.keys() - set(keys)
    if missing or unexpected:
        raise ManifestError(f"{field} 字段不匹配（缺少 {sorted(missing)}，未知 {sorted(unexpected)}）")
    return value


@cache
def _model_fields(model) -> dict:
    return get_type_hints(model)


def _decode(model, value, field: str):
    origin = get_origin(model)
    args = get_args(model)
    if origin is UnionType and type(None) in args:
        if value is None:
            return None
        return _decode(next(arg for arg in args if arg is not type(None)), value, field)
    if origin is Literal:
        if type(value) is str and value in args:
            return value
        raise ManifestError(f"{field} 的值无效")
    if origin is tuple:
        if not isinstance(value, list):
            raise ManifestError(f"{field} 应为 JSON 数组")
        return tuple(_decode(args[0], entry, f"{field}[{index}]") for index, entry in enumerate(value))
    if is_dataclass(model):
        members = _model_fields(model)
        obj = _object(value, field, members)
        return model(**{name: _decode(kind, obj[name], f"{field}.{name}") for name, kind in members.items()})
    if model in (Path, PurePosixPath, date, datetime):
        if not isinstance(value, str):
            raise ManifestError(f"{field} 应为字符串")
        try:
            if model is Path:
                return _absolute_path(Path(value))
            if model is PurePosixPath:
                path = _relative_path(PurePosixPath(value))
                if path.as_posix() != value:
                    raise ValueError("相对路径必须使用规范的斜杠分隔")
                return path
            parsed = model.fromisoformat(value)
            if model is datetime and parsed.utcoffset() is None:
                raise ValueError("时间必须有 UTC 偏移")
            return parsed
        except ValueError as exc:
            raise ManifestError(f"{field} 无效（{exc}）") from exc
    if type(value) is not model:
        raise ManifestError(f"{field} 应为 {model.__name__}")
    if model is str and any(0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise ManifestError(f"{field} 含无效 Unicode 字符")
    return value


def _read_json(path: Path):
    try:
        path = _absolute_path(path.absolute())
        with _guard_directory(path.parent), _open_regular(path, allow_replace=True) as stream:
            return _decode_objects(json.loads(stream.read().decode("utf-8-sig"), object_pairs_hook=_ObjectPairs))
    except (OSError, ValueError, RecursionError) as exc:
        raise ManifestError(f"无法读取 JSON {path}（{exc}）") from exc


def _publish_new(staged: Path, destination: Path) -> None:
    if os.name == "nt":
        staged.rename(destination)
    else:
        os.link(staged, destination, follow_symlinks=False)


def _write_json(path: Path, document: dict, *, replace: bool = False) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent,
                                         prefix=".courseflow-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(document, stream, ensure_ascii=False, indent=2, default=_encode)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        if replace:
            os.replace(temporary, path)
        else:
            _publish_new(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _plan_fields(plan: Plan) -> dict:
    return {
        "schema_version": _VERSION,
        "plan_id": plan.plan_id,
        "source_root": plan.source_root,
        "output_root": plan.output_root,
        "rules": json.loads(plan.rules_json),
        "scan_notices": plan.scan_notices,
    }


def _require_valid_plan(plan: Plan) -> None:
    issues = validate_plan(plan)
    if issues:
        issue = issues[0]
        location = f" · {issue.relative_path}" if issue.relative_path else ""
        raise ManifestError(f"计划结构无效{location}（{issue.message}）")


def _version(document: dict) -> None:
    if type(document["schema_version"]) is not int or document["schema_version"] != _VERSION:
        raise ManifestError("只支持 JSON 整数版本 1")


def _decode_plan(document: dict, items: tuple[PlanItem, ...]) -> Plan:
    if not isinstance(document["rules"], dict):
        raise ManifestError("$.rules 应为 JSON 对象")
    plan = Plan(
        _decode(str, document["plan_id"], "$.plan_id"),
        _decode(Path, document["source_root"], "$.source_root"),
        _decode(Path, document["output_root"], "$.output_root"),
        json.dumps(document["rules"], ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        _decode(tuple[ScanNotice, ...], document["scan_notices"], "$.scan_notices"),
        items,
    )
    _require_valid_plan(plan)
    return plan


def save_plan(path: Path, plan: Plan) -> None:
    """显式导出新文件。计划本身可在未导出时使用。"""
    _require_valid_plan(plan)
    try:
        path = _absolute_path(path.absolute())
        with _guard_directory(path.parent):
            target = path.parent.resolve(strict=True) / path.name
            if target.is_relative_to(plan.source_root):
                raise ManifestError("预览计划文件必须导出到源目录之外")
            _write_json(target, {**_plan_fields(plan), "items": plan.items})
    except (OSError, _UnsafePath) as exc:
        raise ManifestError(f"无法导出计划 {path}（{exc}）") from exc


def load_plan(path: Path) -> Plan:
    document = _object(_read_json(path), "$", (*_COMMON_FIELDS, "items"))
    _version(document)
    return _decode_plan(document, _decode(tuple[PlanItem, ...], document["items"], "$.items"))


def load_decisions(path: Path) -> tuple[ReviewDecision, ...]:
    document = _read_json(path)
    if not isinstance(document, list):
        raise ManifestError("人工决策文件应为 JSON 数组")
    defaults = dict(course_id=None, unit_number=None, material_type=None)
    entries = []
    for index, value in enumerate(document):
        field = f"$[{index}]"
        if not isinstance(value, dict):
            raise ManifestError(f"{field} 应为 JSON 对象")
        if value.get("action") == "override" and not defaults.keys() <= value.keys():
            raise ManifestError(f"{field} 人工修正必须明确填写课程、编号（可空）和资料类型")
        entries.append(_decode(ReviewDecision, {**defaults, **value}, field))
    return tuple(entries)


def _write_run_manifest(run_dir: Path, run_id: str, plan: Plan, status: str,
                        records: list[ExecutionRecord | None], *, initial: bool = False) -> None:
    rows = [record if record is not None else {
        "item": item, "status": "planned", "finished_at": None, "target_sha256": None,
        "error_code": None, "error_message": None,
    } for item, record in zip(plan.items, records, strict=True)]
    document = _plan_fields(plan)
    # 保持与 v1 协议相同的顶层字段顺序。
    version = document.pop("schema_version")
    _write_json(run_dir / "manifest.json", {
        "schema_version": version, "run_id": run_id, "status": status, **document, "records": rows,
    }, replace=not initial)


def _run_status(records: tuple[ExecutionRecord, ...]) -> Literal["completed", "partial_failure", "cancelled"]:
    if any(record.status == "cancelled" for record in records):
        return "cancelled"
    if any(record.status == "failed" for record in records):
        return "partial_failure"
    return "completed"


def _check_records(records: tuple[ExecutionRecord, ...]) -> None:
    allowed = {
        "copy": {"copied", "failed", "cancelled"}, "skip_duplicate": {"skipped_duplicate", "failed", "cancelled"},
        "skip_user": {"skipped_user"}, "hold_review": {"held_review"},
    }
    copied = {}
    for index, record in enumerate(records):
        field = f"$.records[{index}]"
        if record.status not in allowed[record.item.action]:
            raise ManifestError(f"{field} 的执行状态与计划动作不一致")
        if record.status == "failed":
            if not record.error_code or not record.error_message:
                raise ManifestError(f"{field} 缺少失败原因")
        elif record.error_code is not None or record.error_message is not None:
            raise ManifestError(f"{field} 的正常终态不能包含错误字段")
        if record.status in ("copied", "skipped_duplicate"):
            if record.target_sha256 != record.item.source_sha256:
                raise ManifestError(f"{field} 的目标校验值与源校验值不一致")
            if record.status == "copied":
                copied[record.item.file.relative_path] = record.target_sha256
            elif copied.get(record.item.duplicate_of) != record.target_sha256:
                raise ManifestError(f"{field} 的重复项缺少已成功的原项")
        elif record.target_sha256 is not None:
            raise ManifestError(f"{field} 的执行状态与目标校验值不一致")


def load_run(run_dir: Path) -> RunResult:
    """读取终态，运行目录以调用方当前提供的位置为准。"""
    document = _object(_read_json(run_dir / "manifest.json"), "$", (*_COMMON_FIELDS, "run_id", "status", "records"))
    _version(document)
    run_id = _decode(str, document["run_id"], "$.run_id")
    try:
        _path_component(run_id)
    except _UnsafePath as exc:
        raise ManifestError(f"$.run_id 无效（{exc}）") from exc
    if document["status"] == "running":
        raise ManifestError("运行清单仍在运行或曾中断，尚无终态")
    status = _decode(Literal["completed", "partial_failure", "cancelled"], document["status"], "$.status")
    records = _decode(tuple[ExecutionRecord, ...], document["records"], "$.records")
    plan = _decode_plan(document, tuple(record.item for record in records))
    _check_records(records)
    if status != _run_status(records):
        raise ManifestError("$.status 与终态记录不一致")
    return RunResult(run_id, run_dir.absolute(), plan, status, records)
