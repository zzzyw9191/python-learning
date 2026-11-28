import json
import os
import stat
import subprocess
import sys
from collections import Counter
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

import pytest

from courseflow.config import RulesError, load_rules
from courseflow.core.classifier import classify
from courseflow.core.models import FileRecord, ScanNotice
from courseflow.core.scanner import ScanError, scan
from samples.build_samples import build_samples, read_cases


ROOT = Path(__file__).resolve().parents[1]
RULES_PATH = ROOT / "config/rules.json"


@pytest.fixture
def rules():
    return load_rules(RULES_PATH)


@pytest.fixture
def config_json():
    return json.loads(RULES_PATH.read_text(encoding="utf-8"))


@pytest.fixture
def source(tmp_path):
    directory = tmp_path / "样例输入"
    build_samples(directory)
    return directory


def write_rules(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def classify_path(path, rules):
    relative = PurePosixPath(path)
    record = FileRecord(ROOT.joinpath(*relative.parts), relative, 0, 0, relative.suffix.lower())
    return classify(record, rules)


def test_phase0_samples_match_all_38_labels(source, rules):
    def files_state():
        return {path.relative_to(source).as_posix(): (path.read_bytes(), path.stat().st_mtime_ns)
                for path in source.rglob("*") if path.is_file()}

    original = files_state()
    records = {}
    notices = {}
    for entry in scan(source, rules.scan_options(ROOT)):
        if isinstance(entry, ScanNotice):
            assert entry.kind == "filtered"
            notices[entry.relative_path.as_posix()] = (entry.code, entry.entry_kind)
        else:
            assert entry.source_path == source.joinpath(*entry.relative_path.parts)
            assert entry.source_path.is_absolute()
            contents, modified = original[entry.relative_path.as_posix()]
            assert (entry.size_bytes, entry.mtime_ns) == (len(contents), modified)
            assert entry.suffix == entry.source_path.suffix.lower()
            records[entry.relative_path.as_posix()] = classify(entry, rules)

    expected_files = set()
    expected_notices = {}
    for case in read_cases():
        path, code = case["path"], case["filter"]
        if code == "DIR_EXCLUDED":
            expected_notices[path.split("/")[0]] = (code, "directory")
        elif code:
            expected_notices[path] = (code, "file")
        else:
            expected_files.add(path)
            result = records[path]
            assert result.relative_path.as_posix() == path, case["id"]
            actual = (result.course_id or "", str(result.unit_number or ""), result.material_type or "",
                      result.status, str(result.explicit_date or ""))
            expected = tuple(case[key] for key in ("course_id", "unit", "material_type", "status", "date"))
            assert actual == expected, case["id"]
            assert case["reason"] in {evidence.code for evidence in result.evidence}, case["id"]
    assert records.keys() == expected_files
    assert notices == expected_notices
    assert Counter(result.status for result in records.values()) == {"ready": 21, "needs_review": 11}
    assert files_state() == original


def test_configured_pdf_filter(source, config_json, tmp_path):
    config_json["scan"]["allowed_suffixes"] = [".PDF"]
    rules = load_rules(write_rules(tmp_path / "pdf.json", config_json))
    entries = list(scan(source, rules.scan_options(ROOT)))
    paths = {item.relative_path.as_posix() for item in entries if isinstance(item, FileRecord)}
    ids = {"S04", "S05", "S06", "S09", "S10", "S13", "S23", "S30"}
    assert paths == {case["path"] for case in read_cases() if case["id"] in ids}
    assert sum(isinstance(item, ScanNotice) and item.code == "SUFFIX_NOT_ALLOWED" for item in entries) == 24


def test_scan_single_layer(source, rules, monkeypatch):
    scandir = os.scandir
    opened = []

    def record_open(directory):
        opened.append(directory)
        return scandir(directory)

    monkeypatch.setattr(os, "scandir", record_open)
    entries = list(scan(source, rules.scan_options(ROOT, recursive=False)))
    assert opened == [source]
    files = [item for item in entries if isinstance(item, FileRecord)]
    assert len(files) == 22
    assert all(item.relative_path.parent == PurePosixPath(".") for item in files)
    assert {item.code for item in entries if isinstance(item, ScanNotice)} == {
        "DIR_EXCLUDED", "NAME_PREFIX", "SUFFIX_IGNORED",
    }


def test_project_environment_cache_and_output_are_pruned(tmp_path, config_json, monkeypatch):
    source = tmp_path / "source"
    project = source / "custom-project"
    output = source / "custom-output"
    environment = source / "custom-env"
    cache = source / "__PYCACHE__"
    for directory in (project, output, environment, cache):
        directory.mkdir(parents=True)
        (directory / "descendant.txt").touch()
    (source / "visible.txt").touch()
    config_json["scan"]["excluded_dir_names"] = []
    rules = load_rules(write_rules(tmp_path / "empty-dir-names.json", config_json))
    options = rules.scan_options(project, (output, environment))
    scandir = os.scandir
    opened = []

    def record_open(directory):
        opened.append(directory)
        return scandir(directory)

    monkeypatch.setattr(os, "scandir", record_open)
    entries = list(scan(source, options))
    assert opened == [source]
    assert [item.relative_path.name for item in entries if isinstance(item, FileRecord)] == ["visible.txt"]
    assert {item.relative_path.name for item in entries if isinstance(item, ScanNotice)} == {
        directory.name for directory in (project, output, environment, cache)
    }
    for directory in (project, output, environment, cache):
        with pytest.raises(ScanError, match="源目录位于"):
            list(scan(directory, options))


def test_scan_empty_missing_and_non_directory(tmp_path, rules):
    options = rules.scan_options(ROOT)
    assert list(scan(tmp_path, options)) == []
    with pytest.raises(ScanError, match="无法访问源目录"):
        list(scan(tmp_path / "missing", options))
    file = tmp_path / "regular.txt"
    file.touch()
    with pytest.raises(ScanError, match="不是目录"):
        list(scan(file, options))


def test_unreadable_root_stops_and_unreadable_child_is_reported(tmp_path, rules, monkeypatch):
    source = tmp_path / "source"
    child = source / "closed"
    child.mkdir(parents=True)
    (source / "visible.txt").touch()
    scandir = os.scandir

    def denied_directory(directory):
        if directory == child:
            raise PermissionError("模拟访问被拒绝")
        return scandir(directory)

    monkeypatch.setattr(os, "scandir", denied_directory)
    options = rules.scan_options(ROOT)
    with pytest.raises(ScanError, match="无法读取源目录"):
        list(scan(child, options))
    results = list(scan(source, options))
    assert {item.relative_path.name for item in results if isinstance(item, FileRecord)} == {"visible.txt"}
    notice, = (item for item in results if isinstance(item, ScanNotice))
    assert (notice.relative_path.name, notice.kind, notice.entry_kind, notice.code) == (
        "closed", "error", "directory", "DIR_UNREADABLE",
    )


def test_metadata_error_and_non_link_reparse_entry(tmp_path, rules, monkeypatch):
    for name in ("unreadable.txt", "placeholder", "symbolic.txt", "visible.txt"):
        (tmp_path / name).touch()
    real_scandir = os.scandir

    def denied_stat(*, follow_symlinks):
        assert follow_symlinks is False
        raise PermissionError("模拟元数据访问被拒绝")

    def reparse_stat(*, follow_symlinks):
        assert follow_symlinks is False
        return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=(
            stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_DIRECTORY
        ))

    def symbolic_stat(*, follow_symlinks):
        assert follow_symlinks is False
        return SimpleNamespace(st_mode=stat.S_IFLNK)

    @contextmanager
    def with_entries(directory):
        assert directory == tmp_path
        with real_scandir(directory) as entries:
            substitutes = {
                "unreadable.txt": denied_stat, "placeholder": reparse_stat, "symbolic.txt": symbolic_stat,
            }
            yield (SimpleNamespace(name=entry.name, stat=substitutes[entry.name])
                   if entry.name in substitutes else entry for entry in entries)

    monkeypatch.setattr(os, "scandir", with_entries)
    results = list(scan(tmp_path, rules.scan_options(ROOT)))
    assert {item.relative_path.name for item in results if isinstance(item, FileRecord)} == {"visible.txt"}
    assert {item.relative_path.name: (item.kind, item.entry_kind, item.code)
            for item in results if isinstance(item, ScanNotice)} == {
        "unreadable.txt": ("error", "unknown", "ENTRY_UNREADABLE"),
        "placeholder": ("filtered", "directory", "REPARSE_POINT"),
        "symbolic.txt": ("filtered", "unknown", "REPARSE_POINT"),
    }


def test_real_symlinks_are_filtered(tmp_path, rules):
    source = tmp_path / "source"
    source.mkdir()
    external = tmp_path / "external"
    (external / "nested").mkdir(parents=True)
    (external / "private.txt").touch()
    try:
        (source / "dir-link").symlink_to(external, target_is_directory=True)
        (source / "file-link.txt").symlink_to(external / "private.txt")
        (source / "broken.txt").symlink_to(external / "missing.txt")
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("当前 Windows 会话无法创建符号链接")
        raise
    options = rules.scan_options(ROOT)
    results = list(scan(source, options))
    assert {(item.relative_path.name, item.code) for item in results if isinstance(item, ScanNotice)} == {
        ("dir-link", "REPARSE_POINT"), ("file-link.txt", "REPARSE_POINT"), ("broken.txt", "REPARSE_POINT"),
    }
    assert all(isinstance(item, ScanNotice) for item in results)
    with pytest.raises(ScanError, match="链接或重解析点"):
        list(scan(source / "dir-link" / "nested", options))


@pytest.mark.skipif(os.name != "nt", reason="Windows 目录联接用例")
def test_real_windows_junction_is_filtered(tmp_path, rules):
    import _winapi

    source = tmp_path / "source"
    source.mkdir()
    external = tmp_path / "external"
    (external / "nested").mkdir(parents=True)
    (external / "nested" / "private.txt").touch()
    junction = source / "junction"
    _winapi.CreateJunction(str(external), str(junction))
    assert junction.is_junction()

    options = rules.scan_options(ROOT)
    notice, = scan(source, options)
    assert isinstance(notice, ScanNotice)
    assert (notice.relative_path.name, notice.entry_kind, notice.code) == ("junction", "directory", "REPARSE_POINT")
    for selected in (junction, junction / "nested"):
        with pytest.raises(ScanError, match="链接或重解析点"):
            list(scan(selected, options))


@pytest.mark.parametrize(("token", "expected"), [
    ("0004", 4), ("99", 99), ("〇三", 3), ("零八", 8), ("两", 2),
    ("十", 10), ("十一", 11), ("二十", 20), ("九十九", 99),
    ("0", None), ("100", None), ("零", None), ("一百", None), ("二二", None), ("一十二十", None),
])
def test_arabic_and_chinese_units(token, expected, rules):
    result = classify_path(f"Python_第{token}章_笔记.txt", rules)
    assert result.unit_number == expected
    assert result.status == ("needs_review" if expected is None else "ready")
    assert ("UNIT_INVALID" if expected is None else "UNIT_FILENAME") in {item.code for item in result.evidence}


def test_unit_modes_default_course_and_prefix(tmp_path, config_json):
    options = config_json["classification"]
    options.update(mode="single_course", default_course_id="python", allow_numeric_prefix=True)
    path = tmp_path / "alternatives.json"
    chapter = load_rules(write_rules(path, config_json))
    paths = {case["id"]: case["path"] for case in read_cases() if not case["filter"]}
    for sample_id, expected in {
        "S06": ("python", None, "ready"), "S11": (None, 2, "needs_review"),
        "S15": ("python", None, "ready"), "S16": ("python", 3, "ready"), "S17": ("python", 3, "ready"),
    }.items():
        result = classify_path(paths[sample_id], chapter)
        assert (result.course_id, result.unit_number, result.status) == expected
    for filename in ("3. Python_第100章_笔记.txt", "3. Python_第02章第04章_笔记.txt"):
        result = classify_path(filename, chapter)
        assert result.unit_number is None and result.status == "needs_review"
    assert classify_path("第04章/3. Python_笔记.txt", chapter).unit_number == 4
    assert classify_path("Python_第03章和第三章_笔记.txt", chapter).unit_number == 3
    assert classify_path("00. Python_笔记.txt", chapter).unit_number is None
    assert classify_path("01. Python_笔记.txt", chapter).unit_number == 1
    options.update(chapter_mode="week")
    week = load_rules(write_rules(path, config_json))
    assert classify_path(paths["S24"], week).unit_number == 3
    assert classify_path(paths["S01"], week).unit_number is None


def test_parent_context_is_per_field_and_can_be_disabled(tmp_path, rules, config_json):
    parts = "高数/第01章/普通/Python/第04章/笔记附件/记录.pdf"
    result = classify_path(parts, rules)
    assert (result.course_id, result.unit_number, result.material_type) == ("python", 4, "其他资料")
    result = classify_path("Python/第4章/NOTES/记录.pptx", rules)
    assert (result.course_id, result.unit_number, result.material_type) == ("python", 4, "笔记")
    assert all(item.origin != "suffix" for item in result.evidence)
    parent_conflict = classify_path("Python和高数/第3章/记录.pdf", rules)
    assert parent_conflict.course_id is None and parent_conflict.status == "needs_review"
    assert any(item.code == "COURSE_CONFLICT" and item.origin == "parent" for item in parent_conflict.evidence)
    config_json["classification"]["use_parent_context"] = False
    disabled = load_rules(write_rules(tmp_path / "filename-only.json", config_json))
    for sample_id, expected in {"S08": (None, None), "S10": ("python", 2), "S29": ("python", 3)}.items():
        path = next(case["path"] for case in read_cases() if case["id"] == sample_id)
        result = classify_path(path, disabled)
        assert (result.course_id, result.unit_number) == expected
        assert all(item.origin != "parent" for item in result.evidence)


def test_source_root_is_not_classification_evidence(tmp_path, rules):
    source = tmp_path / "Python_第03章_笔记"
    source.mkdir()
    (source / "资料.txt").touch()
    record, = scan(source, rules.scan_options(ROOT))
    result = classify(record, rules)
    assert (result.course_id, result.unit_number, result.material_type) == (None, None, "其他资料")


def test_alias_ascii_boundary_and_same_course_alias_deduplication(rules):
    for filename in ("XPython_讲义.pdf", "Python3_讲义.pdf", "CPythonic_讲义.pdf"):
        assert classify_path(filename, rules).course_id is None
    for filename in ("学PYTHON课件.pdf", "Python-PYTHON编程_讲义.pdf", "+python_讲义.pdf"):
        result = classify_path(filename, rules)
        assert result.course_id == "python" and result.status == "ready"


def test_dates_are_nonblocking_and_read_from_filename_only(rules):
    result = classify_path("2024-01-01/Python_2024-02-29_2024-02-29_笔记.md", rules)
    assert result.explicit_date.isoformat() == "2024-02-29"
    result = classify_path("Python_2024-02-29_2025-02-30_2024-03-01_笔记.md", rules)
    assert result.explicit_date is None and result.status == "ready"
    assert {"DATE_INVALID", "DATE_CONFLICT"} <= {item.code for item in result.evidence}
    result = classify_path("2024-01-01/Python_2025-02-30_笔记.md", rules)
    assert result.explicit_date is None and result.status == "ready"
    assert "DATE_INVALID" in {item.code for item in result.evidence}


@pytest.mark.parametrize(("keys", "value", "field"), [
    (("schema_version",), 2, "$.schema_version"),
    (("schema_version",), True, "$.schema_version"),
    (("scan", "unexpected"), [], "$.scan.unexpected"),
    (("scan", "recursive"), 1, "$.scan.recursive"),
    (("scan", "allowed_suffixes"), [], "$.scan.allowed_suffixes"),
    (("scan", "allowed_suffixes"), ["pdf"], "$.scan.allowed_suffixes[0]"),
    (("scan", "allowed_suffixes"), [".PDF", ".pdf"], "$.scan.allowed_suffixes[1]"),
    (("scan", "excluded_dir_names"), [".git", ".GIT"], "$.scan.excluded_dir_names[1]"),
    (("classification", "chapter_mode"), "month", "$.classification.chapter_mode"),
    (("classification", "default_course_id"), "python", "$.classification.default_course_id"),
    (("classification", "courses", "math", "label"), "CoM¹.txt", "$.classification.courses.math.label"),
    (("classification", "courses", "math", "label"), "高数.", "$.classification.courses.math.label"),
    (("classification", "courses", "math", "label"), "pYtHoN", "$.classification.courses.math.label"),
    (("classification", "courses", "BadID"), {}, "$.classification.courses.BadID"),
    (("classification", "type_keywords", "待确认"), [], "$.classification.type_keywords.待确认"),
    (("classification", "type_keywords", "目录/类型"), [], "$.classification.type_keywords.目录/类型"),
    (("classification", "unit_patterns", "week"), [], "$.classification.unit_patterns.week"),
    (("classification", "unit_patterns", "chapter"), ["("], "$.classification.unit_patterns.chapter[0]"),
    (("classification", "unit_patterns", "chapter"), [r"第([0-9]+)章"], "$.classification.unit_patterns.chapter[0]"),
    (("classification", "extension_fallback", ".txt"), "未定义", "$.classification.extension_fallback"),
    (("classification", "extension_fallback", ".PPT"), "课件", "$.classification.extension_fallback"),
    (("coverage", "unknown"), {}, "$.coverage.unknown"),
    (("coverage", "math", "units"), [True], "$.coverage.math.units[0]"),
    (("coverage", "math", "units"), [2, 2], "$.coverage.math.units[1]"),
    (("coverage", "math", "material_types"), ["不存在"], "$.coverage.math.material_types[0]"),
])
def test_invalid_rules_report_field(keys, value, field, tmp_path, config_json):
    parent = config_json
    for key in keys[:-1]:
        parent = parent[key]
    parent[keys[-1]] = value
    with pytest.raises(RulesError) as caught:
        load_rules(write_rules(tmp_path / "invalid.json", config_json))
    assert str(caught.value).startswith(field)


def test_duplicate_missing_bad_json_and_unreadable_rules(tmp_path, config_json):
    path = tmp_path / "rules.json"
    with pytest.raises(RulesError, match="无法读取规则文件"):
        load_rules(path)
    path.write_bytes(b"\xff")
    with pytest.raises(RulesError, match="无法读取规则文件"):
        load_rules(path)
    path.write_text("{", encoding="utf-8")
    with pytest.raises(RulesError, match="规则 JSON 无效"):
        load_rules(path)
    path.write_text('{"scan":{"recursive":true,"recursive":false}}', encoding="utf-8")
    with pytest.raises(RulesError, match=r"\$\.scan\.recursive：JSON 键重复"):
        load_rules(path)
    del config_json["scan"]["recursive"]
    with pytest.raises(RulesError, match=r"\$\.scan\.recursive：缺少字段"):
        load_rules(write_rules(path, config_json))


@pytest.mark.parametrize("default_id", [None, "unknown"])
def test_single_course_requires_existing_default(tmp_path, config_json, default_id):
    config_json["classification"].update(mode="single_course", default_course_id=default_id)
    with pytest.raises(RulesError, match=r"\$\.classification\.default_course_id"):
        load_rules(write_rules(tmp_path / "single.json", config_json))


def test_normalized_snapshot_round_trips_and_accepts_empty_optional_collections(tmp_path, config_json):
    config_json["coverage"] = {}
    config_json["scan"]["ignored_suffixes"] = [".TMP"]
    config_json["classification"]["courses"]["math"]["aliases"] = []
    config_json["classification"]["type_keywords"]["课件"] = []
    config_json["classification"]["extension_fallback"] = {".PPTX": "课件"}
    loaded = load_rules(write_rules(tmp_path / "original.json", config_json))
    assert not loaded.coverage and not loaded.courses["math"].aliases
    assert loaded.ignored_suffixes == (".tmp",)
    assert loaded.extension_fallback == {".pptx": "课件"}
    assert json.loads(loaded.rules_json)["scan"]["ignored_suffixes"] == [".tmp"]
    snapshot = tmp_path / "snapshot.json"
    snapshot.write_text(loaded.rules_json, encoding="utf-8-sig")
    restored = load_rules(snapshot)
    assert restored == loaded
    assert classify_path("高数_无标题.pptx", restored).material_type == "课件"


def cli(*args, cwd):
    return subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "main.py"), "scan", *map(str, args)],
                          cwd=cwd, capture_output=True, encoding="utf-8", timeout=15)


def test_cli_scans_classifies_and_does_not_create_output(source, tmp_path):
    output = tmp_path / "不应创建的输出"
    result = cli("--source", source, "--output", output, cwd=tmp_path)
    assert result.returncode == 0 and not result.stderr
    assert "扫描文件 32（就绪 21，待确认 11），过滤文件 2，剪枝目录 4" in result.stdout
    assert "Python_第3章_课件.pptx | Python / 第03章 / 课件" in result.stdout
    assert "文件名日期 2026-11-28" in result.stdout
    assert "修改时间" in result.stdout and "COURSE_CONFLICT" in result.stdout
    assert not output.exists()


def test_cli_single_layer_and_explicit_output_exclusion(source, tmp_path):
    output = source / "自定义输出"
    output.mkdir()
    (output / "Python_第03章_笔记.txt").touch()
    result = cli("--source", source, "--output", output, "--no-recursive", cwd=tmp_path)
    assert result.returncode == 0
    assert "扫描文件 22" in result.stdout
    assert "自定义输出（DIR_EXCLUDED）" in result.stdout
    assert "自定义输出/Python_第03章_笔记.txt" not in result.stdout


def test_cli_fails_cleanly_when_source_or_rules_cannot_be_read(tmp_path):
    result = cli("--source", tmp_path / "missing", cwd=tmp_path)
    assert result.returncode == 1 and "无法访问源目录" in result.stderr
    result = cli("--source", tmp_path, "--rules", tmp_path / "missing.json", cwd=tmp_path)
    assert result.returncode == 1 and "无法读取规则文件" in result.stderr


def test_cli_shows_modification_time_before_unix_epoch(tmp_path):
    file = tmp_path / "Python_旧资料.txt"
    file.touch()
    os.utime(file, ns=(0, -1_000_000_000))
    result = cli("--source", tmp_path, cwd=tmp_path)
    assert result.returncode == 0 and not result.stderr
    assert "修改时间 1969-12-31T23:59:59+00:00" in result.stdout
