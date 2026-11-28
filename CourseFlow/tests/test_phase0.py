import json
import re
from collections import Counter
from datetime import date
from pathlib import Path, PurePosixPath

import pytest

from courseflow.core.models import FileRecord
from samples.build_samples import build_samples, read_cases


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def rules():
    return json.loads((ROOT / "config/rules.json").read_text(encoding="utf-8"))


def test_sample_config_and_coverage_are_consistent(rules):
    assert rules["schema_version"] == 1
    scan = rules["scan"]
    assert scan["recursive"] is True
    assert {".venv", "__pycache__", "output"} <= set(scan["excluded_dir_names"])
    classification = rules["classification"]
    assert classification["mode"] == "multi_course"
    assert classification["default_course_id"] is None
    assert classification["use_parent_context"] is True
    assert classification["allow_numeric_prefix"] is False
    keywords = classification["type_keywords"]
    assert set(classification["extension_fallback"].values()) <= keywords.keys()
    for periods in classification["unit_patterns"].values():
        for pattern in periods:
            assert "unit" in re.compile(pattern).groupindex
    for course, expected in rules["coverage"].items():
        assert course in classification["courses"]
        assert len(expected["units"]) == len(set(expected["units"]))
        assert all(1 <= unit <= 99 for unit in expected["units"])
        assert set(expected["material_types"]) <= keywords.keys()


def test_human_labels_have_valid_fields(rules):
    cases = read_cases()
    assert len(cases) == 38
    assert len({case["id"] for case in cases}) == len(cases)
    paths = [PurePosixPath(case["path"]) for case in cases]
    assert len({path.as_posix().casefold() for path in paths}) == len(paths)
    assert all(not path.is_absolute() and ".." not in path.parts for path in paths)
    assert Counter(case["status"] for case in cases) == {
        "ready": 21, "needs_review": 11, "": 6,
    }
    classification = rules["classification"]
    for case in cases:
        assert None not in case
        if case["filter"]:
            label_keys = ("course_id", "unit", "material_type", "status", "reason", "date")
            assert not any(case[key] for key in label_keys)
            continue
        assert case["reason"]
        if case["course_id"]:
            assert case["course_id"] in classification["courses"]
        if case["material_type"]:
            assert case["material_type"] in {*classification["type_keywords"], "其他资料"}
        if case["unit"]:
            assert 1 <= int(case["unit"]) <= 99
        if case["date"]:
            date.fromisoformat(case["date"])


def test_sample_generation_reproduces_paths_and_bytes(tmp_path):
    left, right = tmp_path / "source-1", tmp_path / "source-2"
    build_samples(left)
    build_samples(right)
    expected = {case["path"]: (case["content"] + "\n").encode("utf-8") for case in read_cases()}
    for directory in (left, right):
        assert {p.relative_to(directory).as_posix(): p.read_bytes()
                for p in directory.rglob("*") if p.is_file()} == expected


def test_sample_generation_preserves_existing_directory(tmp_path):
    destination = tmp_path / "existing"
    destination.mkdir()
    existing = destination / "保留.txt"
    existing.write_bytes(b"keep")
    with pytest.raises(FileExistsError):
        build_samples(destination)
    assert list(destination.iterdir()) == [existing]
    assert existing.read_bytes() == b"keep"


def test_same_name_content_cases_are_real(tmp_path):
    source = tmp_path / "source"
    build_samples(source)
    rows = {case["id"]: source / case["path"] for case in read_cases()}
    assert len({rows[key].name.casefold() for key in ("S25", "S26", "S27")}) == 1
    assert rows["S25"].read_bytes() != rows["S26"].read_bytes()
    assert rows["S25"].read_bytes() == rows["S27"].read_bytes() == rows["S28"].read_bytes()
    assert rows["S25"].name.casefold() != rows["S28"].name.casefold()


def test_core_record_uses_absolute_source_and_portable_relative_path(tmp_path):
    source = tmp_path / "source"
    build_samples(source)
    relative = PurePosixPath("Python/第04章/笔记/课堂记录.txt")
    file = source.joinpath(*relative.parts)
    info = file.stat()
    record = FileRecord(file, relative, info.st_size, info.st_mtime_ns, file.suffix)
    assert record.source_path.is_absolute()
    assert record.relative_path.as_posix() == "Python/第04章/笔记/课堂记录.txt"
    assert record.size_bytes == len(b"s08\n")
