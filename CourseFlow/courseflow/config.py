"""加载并校验 Phase 1 使用的规则 JSON。"""

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Literal

from courseflow.core.models import ScanOptions


class RulesError(ValueError):
    """规则文件无法读取，或其中的字段不符合规则契约。"""


@dataclass(frozen=True)
class CourseRule:
    label: str
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class CoverageRule:
    units: tuple[int, ...]
    material_types: tuple[str, ...]


@dataclass(frozen=True)
class RulesConfig:
    recursive: bool
    excluded_dir_names: tuple[str, ...]
    ignored_name_prefixes: tuple[str, ...]
    ignored_suffixes: tuple[str, ...]
    allowed_suffixes: tuple[str, ...] | None
    mode: Literal["single_course", "multi_course"]
    default_course_id: str | None
    use_parent_context: bool
    chapter_mode: Literal["chapter", "week"]
    allow_numeric_prefix: bool
    unit_patterns: Mapping[str, tuple[re.Pattern[str], ...]]
    courses: Mapping[str, CourseRule]
    type_keywords: Mapping[str, tuple[str, ...]]
    extension_fallback: Mapping[str, str]
    coverage: Mapping[str, CoverageRule]
    rules_json: str

    def scan_options(
        self,
        project_root: Path,
        excluded_paths: tuple[Path, ...] = (),
        *,
        recursive: bool | None = None,
    ) -> ScanOptions:
        return ScanOptions(
            project_root=project_root,
            excluded_paths=excluded_paths,
            recursive=self.recursive if recursive is None else recursive,
            excluded_dir_names=self.excluded_dir_names,
            ignored_name_prefixes=self.ignored_name_prefixes,
            ignored_suffixes=self.ignored_suffixes,
            allowed_suffixes=self.allowed_suffixes,
        )


_RESERVED_LABELS = {"待确认", "未识别课程", "未识别章节", "其他资料"}
_DEVICE_NAME = re.compile(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³])", re.I)
_WINDOWS_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')


class _ObjectPairs(list):
    """保留重复键，供遍历完整字段路径时报告。"""


def _error(field: str, reason: str) -> RulesError:
    return RulesError(f"{field}：{reason}")


def _decode_objects(value, field: str = "$"):
    if isinstance(value, _ObjectPairs):
        result = {}
        for key, child in value:
            child_field = f"{field}.{key}"
            if key in result:
                raise _error(child_field, "JSON 键重复")
            result[key] = _decode_objects(child, child_field)
        return result
    if isinstance(value, list):
        return [_decode_objects(child, f"{field}[{i}]") for i, child in enumerate(value)]
    return value


def _object(value, field: str, *keys: str) -> dict:
    if not isinstance(value, dict):
        raise _error(field, "应为对象")
    if keys:
        for key in value:
            if key not in keys:
                raise _error(f"{field}.{key}", "未知字段")
        for key in keys:
            if key not in value:
                raise _error(f"{field}.{key}", "缺少字段")
    return value


def _bool(value, field: str) -> bool:
    if type(value) is not bool:
        raise _error(field, "应为布尔值")
    return value


def _text(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _error(field, "应为非空字符串")
    # JSON 转义可能引入无法编码为 UTF-8 的孤立代理字符。
    if any(0xD800 <= ord(character) <= 0xDFFF for character in value):
        raise _error(field, "包含无效的 Unicode 字符")
    return value


def _component(value, field: str) -> str:
    text = _text(value, field)
    if (_WINDOWS_INVALID.search(text) or text.endswith((".", " "))
            or _DEVICE_NAME.fullmatch(text.split(".", 1)[0].rstrip(" "))
            or len(text.encode("utf-16-le")) > 510):
        raise _error(field, "不是有效的 Windows 路径组件")
    return text


def _label(value, field: str) -> str:
    text = _component(value, field)
    if text in _RESERVED_LABELS:
        raise _error(field, "使用了系统保留名称")
    return text


def _suffix(value, field: str) -> str:
    text = _component(value, field)
    if not text.startswith(".") or text.count(".") != 1:
        raise _error(field, "应为带点的单一扩展名，例如 .pdf")
    return text.lower()


def _sequence[T](
    value, field: str, convert: Callable[[object, str], T], *,
    nonempty: bool = False, ignore_case: bool = True,
) -> tuple[T, ...]:
    if not isinstance(value, list) or (nonempty and not value):
        raise _error(field, "应为非空数组" if nonempty else "应为数组")
    result = []
    seen = set()
    for index, raw in enumerate(value):
        item_field = f"{field}[{index}]"
        item = convert(raw, item_field)
        key = item.casefold() if ignore_case and isinstance(item, str) else item
        if key in seen:
            raise _error(item_field, "值重复")
        seen.add(key)
        result.append(item)
    return tuple(result)


def _choice(value, field: str, *choices: str) -> str:
    if value not in choices:
        raise _error(field, f"应为 {' 或 '.join(choices)}")
    return value


def _unit(value, field: str) -> int:
    if type(value) is not int or not 1 <= value <= 99:
        raise _error(field, "应为 1–99 的整数")
    return value


def _patterns(value) -> dict[str, tuple[re.Pattern[str], ...]]:
    field = "$.classification.unit_patterns"
    patterns = _object(value, field, "chapter", "week")
    result = {}
    for mode, raw_patterns in patterns.items():
        mode_field = f"{field}.{mode}"
        compiled = []
        items = _sequence(raw_patterns, mode_field, _text, nonempty=True, ignore_case=False)
        for i, pattern in enumerate(items):
            item_field = f"{mode_field}[{i}]"
            try:
                rule = re.compile(pattern)
            except (re.error, OverflowError, RecursionError) as exc:
                raise _error(item_field, f"无效正则（{exc}）") from exc
            if "unit" not in rule.groupindex:
                raise _error(item_field, "正则必须包含名为 unit 的捕获组")
            compiled.append(rule)
        result[mode] = tuple(compiled)
    return result


def _courses(value) -> dict[str, CourseRule]:
    field = "$.classification.courses"
    entries = _object(value, field)
    if not entries:
        raise _error(field, "至少需要一门课程")
    result = {}
    labels = set()
    for course_id, raw_course in entries.items():
        course_field = f"{field}.{course_id}"
        if not re.fullmatch(r"[a-z][a-z0-9_]*", course_id):
            raise _error(course_field, "课程 ID 必须以小写 ASCII 字母起始，其余为小写字母、数字或下划线")
        course = _object(raw_course, course_field, "label", "aliases")
        label = _label(course["label"], f"{course_field}.label")
        if label.casefold() in labels:
            raise _error(f"{course_field}.label", "课程展示名重复")
        labels.add(label.casefold())
        aliases = _sequence(course["aliases"], f"{course_field}.aliases", _text)
        result[course_id] = CourseRule(label, aliases)
    return result


def _types(value) -> dict[str, tuple[str, ...]]:
    field = "$.classification.type_keywords"
    result = {}
    names = set()
    for name, raw_keywords in _object(value, field).items():
        type_field = f"{field}.{name}"
        _label(name, type_field)
        if name.casefold() in names:
            raise _error(type_field, "类型名重复")
        names.add(name.casefold())
        result[name] = _sequence(raw_keywords, type_field, _text)
    return result


def _fallback(value, material_types: dict) -> dict[str, str]:
    field = "$.classification.extension_fallback"
    result = {}
    for suffix, raw_type in _object(value, field).items():
        item_field = f"{field}.{suffix}"
        normalized_suffix = _suffix(suffix, item_field)
        if normalized_suffix in result:
            raise _error(item_field, "扩展名重复")
        material_type = _text(raw_type, item_field)
        if material_type not in material_types:
            raise _error(item_field, "引用了未配置的类型")
        result[normalized_suffix] = material_type
    return result


def _coverage(value, courses: dict, material_types: dict) -> dict[str, CoverageRule]:
    result = {}
    for course_id, raw in _object(value, "$.coverage").items():
        field = f"$.coverage.{course_id}"
        if course_id not in courses:
            raise _error(field, "引用了未配置的课程")
        coverage = _object(raw, field, "units", "material_types")
        units = _sequence(coverage["units"], f"{field}.units", _unit, nonempty=True)
        types = _sequence(coverage["material_types"], f"{field}.material_types", _text, nonempty=True)
        for i, name in enumerate(types):
            if name not in material_types:
                raise _error(f"{field}.material_types[{i}]", "引用了未配置的类型")
        result[course_id] = CoverageRule(units, types)
    return result


def load_rules(path: Path) -> RulesConfig:
    """读取 UTF-8 规则文件。错误携带 JSON 字段路径或行列。"""
    try:
        source = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise RulesError(f"无法读取规则文件 {path}（{exc}）") from exc
    return _parse_rules(source)


def _parse_rules(source: str) -> RulesConfig:
    try:
        raw = _decode_objects(json.loads(source, object_pairs_hook=_ObjectPairs))
    except RulesError:
        raise
    except (ValueError, RecursionError) as exc:
        raise RulesError(f"规则 JSON 无效（{exc}）") from exc

    raw = _object(raw, "$", "schema_version", "scan", "classification", "coverage")
    if type(raw["schema_version"]) is not int or raw["schema_version"] != 1:
        raise _error("$.schema_version", "只支持整数版本 1")

    scan_fields = ("recursive", "excluded_dir_names", "ignored_name_prefixes",
                   "ignored_suffixes", "allowed_suffixes")
    scans = _object(raw["scan"], "$.scan", *scan_fields)
    recursive = _bool(scans["recursive"], "$.scan.recursive")
    excluded_dirs = _sequence(scans["excluded_dir_names"], "$.scan.excluded_dir_names", _component)
    ignored_prefixes = _sequence(scans["ignored_name_prefixes"], "$.scan.ignored_name_prefixes", _text)
    ignored_suffixes = _sequence(scans["ignored_suffixes"], "$.scan.ignored_suffixes", _suffix)
    allowed_suffixes = scans["allowed_suffixes"]
    if allowed_suffixes is not None:
        allowed_suffixes = _sequence(allowed_suffixes, "$.scan.allowed_suffixes", _suffix, nonempty=True)

    field = "$.classification"
    classification = _object(
        raw["classification"], field, "mode", "default_course_id", "use_parent_context",
        "chapter_mode", "allow_numeric_prefix", "unit_patterns", "courses",
        "type_keywords", "extension_fallback",
    )
    mode = _choice(classification["mode"], f"{field}.mode", "single_course", "multi_course")
    chapter_mode = _choice(classification["chapter_mode"], f"{field}.chapter_mode", "chapter", "week")
    parent_context = _bool(classification["use_parent_context"], f"{field}.use_parent_context")
    numeric_prefix = _bool(classification["allow_numeric_prefix"], f"{field}.allow_numeric_prefix")
    patterns = _patterns(classification["unit_patterns"])
    courses = _courses(classification["courses"])
    default_id = classification["default_course_id"]
    default_field = f"{field}.default_course_id"
    if mode == "single_course":
        default_id = _text(default_id, default_field)
        if default_id not in courses:
            raise _error(default_field, "引用了未配置的课程")
    elif default_id is not None:
        raise _error(default_field, "多课程模式要求为 null")

    types = _types(classification["type_keywords"])
    fallback = _fallback(classification["extension_fallback"], types)
    coverage = _coverage(raw["coverage"], courses, types)
    scans.update(allowed_suffixes=allowed_suffixes, ignored_suffixes=ignored_suffixes)
    classification["extension_fallback"] = fallback
    return RulesConfig(
        recursive=recursive,
        excluded_dir_names=excluded_dirs,
        ignored_name_prefixes=ignored_prefixes,
        ignored_suffixes=ignored_suffixes,
        allowed_suffixes=allowed_suffixes,
        mode=mode,
        default_course_id=default_id,
        use_parent_context=parent_context,
        chapter_mode=chapter_mode,
        allow_numeric_prefix=numeric_prefix,
        unit_patterns=MappingProxyType(patterns),
        courses=MappingProxyType(courses),
        type_keywords=MappingProxyType(types),
        extension_fallback=MappingProxyType(fallback),
        coverage=MappingProxyType(coverage),
        rules_json=json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
    )
