"""从文件名、相对父目录和扩展名生成分类及可追溯证据。"""

import re
from collections.abc import Callable, Iterable
from datetime import date
from typing import Literal

from courseflow.config import RulesConfig
from courseflow.core.models import Classification, Evidence, FileRecord


_ASCII_TOKEN = re.compile(r"[A-Za-z0-9]+")
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
_CHINESE_DIGITS = {char: index for index, char in enumerate("一二三四五六七八九", 1)}
_NUMBER_PREFIX = re.compile(r"^([0-9]{1,2})[ \t._\-、．)）]")
_DATE = re.compile(r"(?<![0-9])[0-9]{4}-[0-9]{2}-[0-9]{2}(?![0-9])")


def _course_matches(text: str, rules: RulesConfig) -> dict[str, list[str]]:
    matches = {}
    for course_id, course in sorted(rules.courses.items()):
        for alias in (course.label, *course.aliases):
            pattern = re.escape(alias)
            if _ASCII_TOKEN.fullmatch(alias):
                pattern = rf"(?<![A-Za-z0-9]){pattern}(?![A-Za-z0-9])"
            if re.search(pattern, text, re.IGNORECASE | re.ASCII):
                matches.setdefault(course_id, []).append(alias)
    return matches


def _type_matches(text: str, rules: RulesConfig, *, parent: bool = False) -> dict[str, list[str]]:
    text = text.translate(_ASCII_LOWER)
    matches = {}
    for name, keywords in sorted(rules.type_keywords.items()):
        terms = dict.fromkeys((name, *keywords)) if parent else keywords
        for keyword in terms:
            token = keyword.translate(_ASCII_LOWER)
            matched = text == token if parent else token in text
            if matched:
                matches.setdefault(name, []).append(keyword)
    return matches


def _parse_unit(raw: str) -> int | None:
    if re.fullmatch(r"[0-9]+", raw):
        digits = raw.lstrip("0")
        return int(digits) if 1 <= len(digits) <= 2 else None
    raw = raw.lstrip("零〇")
    if raw == "两":
        return 2
    if "十" not in raw:
        return _CHINESE_DIGITS.get(raw)
    tens, _, ones = raw.partition("十")
    if (tens and tens not in _CHINESE_DIGITS) or (ones and ones not in _CHINESE_DIGITS):
        return None
    return 10 * _CHINESE_DIGITS.get(tens, 1) + _CHINESE_DIGITS.get(ones, 0)


def _unit_matches(text: str, rules: RulesConfig) -> dict[int | None, list[str]]:
    matches = {}
    for pattern in rules.unit_patterns[rules.chapter_mode]:
        for match in pattern.finditer(text):
            number = _parse_unit(match["unit"] or "")
            values = matches.setdefault(number, [])
            if match[0] not in values:
                values.append(match[0])
    return matches


def _nearest[T](parents: Iterable[str], match: Callable[[str], dict[T, list[str]]]) -> tuple[str, dict[T, list[str]]]:
    for directory in parents:
        matches = match(directory)
        if matches:
            return directory, matches
    return "", {}


def _resolve[T: (str, int)](
    field: Literal["course", "unit", "type"],
    filename: str,
    filename_matches: dict[T | None, list[str]],
    parent: tuple[str, dict[T | None, list[str]]],
    evidence: list[Evidence],
) -> tuple[T | None, bool]:
    directory, parent_matches = parent
    prefix = field.upper()
    valid_groups = []
    invalid = False
    sources = (("filename", "文件名", filename, filename_matches),
               ("parent", "父目录", directory, parent_matches))
    for origin, label, name, matches in sources:
        if None in matches:
            invalid = True
            evidence.append(Evidence(field, "UNIT_INVALID", origin,
                                     f"{label}「{name}」的编号无效：{', '.join(matches[None])}"))
        valid = {value: terms for value, terms in matches.items() if value is not None}
        valid_groups.append(valid)
        if valid:
            detail = "、".join(f"{value}（{', '.join(terms)}）" for value, terms in valid.items())
            evidence.append(Evidence(field, f"{prefix}_{origin.upper()}", origin, f"{label}「{name}」命中 {detail}"))

    filename_values, parent_values = valid_groups
    if len(filename_values.keys() | parent_values.keys()) > 1:
        if len(filename_values) > 1 or len(parent_values) > 1:
            origin = "filename" if len(filename_values) > 1 else "parent"
            detail = "同一来源含有多个不同候选"
        else:
            origin, detail = "filename", "文件名与最近有证据的父目录结论不同"
        evidence.append(Evidence(field, f"{prefix}_CONFLICT", origin, detail))
        return None, True
    if invalid:
        return None, True
    return next(iter(filename_values or parent_values), None), False


def _explicit_date(filename: str, evidence: list[Evidence]) -> date | None:
    valid = []
    for text in dict.fromkeys(_DATE.findall(filename)):
        try:
            valid.append(date.fromisoformat(text))
        except ValueError:
            evidence.append(Evidence("date", "DATE_INVALID", "filename", f"日期 {text} 不合法"))
    if len(valid) > 1:
        dates = "、".join(value.isoformat() for value in valid)
        evidence.append(Evidence("date", "DATE_CONFLICT", "filename", f"文件名含多个不同日期：{dates}"))
    if len(valid) == 1:
        evidence.append(Evidence("date", "DATE_FILENAME", "filename", f"文件名日期 {valid[0].isoformat()}"))
        return valid[0]
    return None


def classify(record: FileRecord, rules: RulesConfig) -> Classification:
    filename = record.relative_path.stem
    parents = record.relative_path.parts[-2::-1] if rules.use_parent_context else ()
    evidence: list[Evidence] = []

    course, course_conflict = _resolve(
        "course", filename, _course_matches(filename, rules),
        _nearest(parents, lambda name: _course_matches(name, rules)), evidence,
    )
    if course is None and not course_conflict:
        if rules.mode == "single_course":
            course = rules.default_course_id
            evidence.append(Evidence("course", "COURSE_DEFAULT", "configured", f"使用单课程默认值 {course}"))
        else:
            evidence.append(Evidence("course", "COURSE_MISSING", "none", "没有课程证据"))

    unit, unit_conflict = _resolve(
        "unit", filename, _unit_matches(filename, rules),
        _nearest(parents, lambda name: _unit_matches(name, rules)), evidence,
    )
    if unit is None and not unit_conflict:
        number = _NUMBER_PREFIX.match(filename) if rules.allow_numeric_prefix else None
        if number and int(number[1]):
            unit = int(number[1])
            evidence.append(Evidence("unit", "UNIT_PREFIX", "filename", f"使用文件名数字前缀 {number[1]}"))
        else:
            evidence.append(Evidence("unit", "UNIT_MISSING", "none", "没有章节或周次证据"))

    material_type, type_conflict = _resolve(
        "type", filename, _type_matches(filename, rules),
        _nearest(parents, lambda name: _type_matches(name, rules, parent=True)), evidence,
    )
    if material_type is None and not type_conflict:
        material_type = rules.extension_fallback.get(record.suffix)
        if material_type is None:
            material_type = "其他资料"
            evidence.append(Evidence("type", "TYPE_OTHER", "none", "没有具体类型证据，归入其他资料"))
        else:
            evidence.append(Evidence("type", "TYPE_SUFFIX", "suffix", f"扩展名 {record.suffix} 建议为 {material_type}"))

    explicit_date = _explicit_date(filename, evidence)
    needs_review = course is None or unit_conflict or type_conflict
    return Classification(record.relative_path, course, unit, material_type, explicit_date,
                          "needs_review" if needs_review else "ready", tuple(evidence))
