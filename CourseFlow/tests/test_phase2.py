import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path, PurePosixPath

import pytest

from courseflow.config import load_rules
from courseflow.core import executor
from courseflow.core.classifier import classify
from courseflow.core.executor import ExecutionError, execute
from courseflow.core.manifest import ManifestError, load_plan, load_run, save_plan
from courseflow.core.models import FileRecord, ReviewDecision, ScanNotice, ScanSnapshot
from courseflow.core.planner import PlanError, build_plan, validate_plan
from courseflow.core.scanner import scan
from samples.build_samples import build_samples, read_cases


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/manifest_v1.json"


@pytest.fixture
def rules():
    return load_rules(ROOT / "config/rules.json")


@pytest.fixture
def sample(tmp_path):
    source = tmp_path / "阶段二样例"
    build_samples(source)
    return source


def scan_snapshot(source, rules):
    entries = list(scan(source, rules.scan_options(ROOT)))
    snapshot = ScanSnapshot(source, tuple(entry for entry in entries if isinstance(entry, FileRecord)),
                            tuple(entry for entry in entries if isinstance(entry, ScanNotice)))
    return snapshot, tuple(classify(file, rules) for file in snapshot.files)


def make_plan(source, output, rules, decisions=()):
    snapshot, classified = scan_snapshot(source, rules)
    return build_plan(snapshot, classified, decisions, output, rules)


def make_files(source, paths):
    source.mkdir()
    for name, contents in paths.items():
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)
    return source


def file_state(directory):
    return {file.relative_to(directory).as_posix(): (file.read_bytes(), file.stat().st_mtime_ns)
            for file in directory.rglob("*") if file.is_file()}


def results_by_status(result):
    return Counter(record.status for record in result.records)


def target_path(run_dir, item):
    return (run_dir / "materials").joinpath(*item.target_relative_path.parts)


def test_default_sample_plan_is_read_only_and_matches_conflict_expectations(sample, tmp_path, rules):
    output = tmp_path / "不存在的输出根" / "另一级"
    before = file_state(sample)
    snapshot, classified = scan_snapshot(sample, rules)
    plan = build_plan(snapshot, reversed(classified), (), output, rules)
    assert validate_plan(plan) == ()
    assert file_state(sample) == before
    assert sorted(path.name for path in tmp_path.iterdir()) == [sample.name]
    assert not output.parent.exists()
    assert plan.scan_notices == snapshot.notices
    assert Counter(item.action for item in plan.items) == {"copy": 20, "hold_review": 11, "skip_duplicate": 1}
    assert [item.file.relative_path.as_posix() for item in plan.items] == sorted(
        (file.relative_path.as_posix() for file in snapshot.files), key=lambda path: (path.casefold(), path),
    )
    by_path = {item.file.relative_path.as_posix(): item for item in plan.items}
    cases = {case["id"]: case["path"] for case in read_cases()}
    assert by_path[cases["S01"]].target_relative_path.as_posix() == "Python/第03章/课件/Python_第3章_课件.pptx"
    assert by_path[cases["S05"]].target_relative_path.parent.as_posix() == "Python/未识别章节/其他资料"
    first, second, duplicate, different_name = (by_path[cases[f"S{i}"]] for i in range(25, 29))
    assert first.target_relative_path.name == "Python_第08章_作业.py"
    assert second.target_relative_path.name == "python_第08章_作业__2.py"
    assert duplicate.target_relative_path == first.target_relative_path
    assert duplicate.duplicate_of == first.file.relative_path
    assert duplicate.source_sha256 == different_name.source_sha256 == first.source_sha256
    assert second.source_sha256 != first.source_sha256
    assert different_name.action == "copy" and different_name.target_relative_path != first.target_relative_path
    assert all(item.target_relative_path is None and item.source_sha256 is None
               for item in plan.items if item.action == "hold_review")


def test_default_sample_execution_preserves_source_and_serializes_actual_hashes(sample, tmp_path, rules):
    before = file_state(sample)
    plan = make_plan(sample, tmp_path / "results", rules)
    progress = []
    result = execute(plan, on_progress=progress.append)
    assert result.status == "completed"
    assert results_by_status(result) == {"copied": 20, "held_review": 11, "skipped_duplicate": 1}
    assert tuple(progress) == result.records
    assert file_state(sample) == before
    materials = result.run_dir / "materials"
    assert {path.relative_to(materials).as_posix() for path in materials.rglob("*") if path.is_file()} == {
        record.item.target_relative_path.as_posix() for record in result.records if record.status == "copied"
    }
    for record in result.records:
        if record.status in ("copied", "skipped_duplicate"):
            contents = before[record.item.file.relative_path.as_posix()][0]
            assert target_path(result.run_dir, record.item).read_bytes() == contents
            assert record.target_sha256 == record.item.source_sha256 == hashlib.sha256(contents).hexdigest()
    assert load_run(result.run_dir) == result
    data = json.loads((result.run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert tuple(data) == ("schema_version", "run_id", "status", "plan_id", "source_root", "output_root",
                           "rules", "scan_notices", "records")
    assert data["schema_version"] == 1 and isinstance(data["rules"], dict)
    events = [json.loads(line) for line in (result.run_dir / "run.log").read_text(encoding="utf-8").splitlines()]
    assert [event["event"] for event in events] == ["started", *(record.status for record in result.records), "completed"]


def test_named_sample_manual_actions_and_full_override(sample, tmp_path, rules):
    cases = {case["id"]: PurePosixPath(case["path"]) for case in read_cases()}
    actions = (ReviewDecision(cases["S05"], "skip"), ReviewDecision(cases["S06"], "approve_pending"),
               ReviewDecision(cases["S16"], "override", "python", 3, "笔记"))
    plan = make_plan(sample, tmp_path / "output", rules, actions)
    items = {item.file.relative_path: item for item in plan.items}
    held, pending, corrected = (items[cases[sample_id]] for sample_id in ("S05", "S06", "S16"))
    assert held.action == "skip_user" and held.target_relative_path is None
    assert pending.action == "copy" and pending.effective_classification.status == "needs_review"
    assert pending.target_relative_path.parent.as_posix() == "待确认/未识别课程"
    assert corrected.classification.status == "needs_review" and corrected.effective_classification.status == "ready"
    assert corrected.effective_classification.evidence[:-1] == corrected.classification.evidence
    assert corrected.effective_classification.evidence[-1].code == "REVIEW_OVERRIDE"
    assert corrected.target_relative_path.parent.as_posix() == "Python/第03章/笔记"
    result = execute(plan)
    assert results_by_status(result) == {"copied": 21, "skipped_duplicate": 1, "skipped_user": 1, "held_review": 9}
    assert target_path(result.run_dir, pending).read_bytes() == b"s06\n"
    assert load_run(result.run_dir) == result


def test_pending_known_course_and_override_explicit_no_unit(tmp_path, rules):
    original = PurePosixPath("Python_第100章_作业.py")
    another = PurePosixPath("第03章_笔记.txt")
    source = make_files(tmp_path / "source", {original: b"one", another: b"two"})
    plan = make_plan(source, tmp_path / "output", rules, (
        ReviewDecision(original, "approve_pending"), ReviewDecision(another, "override", "python", None, "其他资料"),
    ))
    items = {item.file.relative_path: item for item in plan.items}
    assert items[original].target_relative_path.parent.as_posix() == "待确认/Python"
    assert items[another].target_relative_path.parent.as_posix() == "Python/未识别章节/其他资料"


def test_collision_skips_natural_reserved_number_and_deduplicates_renamed_member(tmp_path, rules):
    source = make_files(tmp_path / "source", {
        "a/Python_作业.txt": b"A", "b/python_作业.txt": b"B", "c/Python_作业.txt": b"B",
        "z/Python_作业__2.txt": b"naturally numbered",
    })
    first, renamed, repeated, natural = make_plan(source, tmp_path / "output", rules).items
    assert first.target_relative_path.name == "Python_作业.txt"
    assert renamed.target_relative_path.name == "python_作业__3.txt"
    assert repeated.target_relative_path == renamed.target_relative_path
    assert repeated.duplicate_of == renamed.file.relative_path
    assert natural.target_relative_path.name == "Python_作业__2.txt"


def test_plan_rejects_missing_duplicate_or_unrelated_paths_and_bad_decisions(tmp_path, rules):
    source = make_files(tmp_path / "source", {"Python_作业.txt": b"one"})
    snapshot, classified = scan_snapshot(source, rules)
    output = tmp_path / "output"
    relative = snapshot.files[0].relative_path
    cases = [
        (replace(snapshot, files=snapshot.files * 2), classified, ()),
        (snapshot, (), ()),
        (snapshot, classified * 2, ()),
        (snapshot, (replace(classified[0], relative_path=PurePosixPath("unrelated.txt")),), ()),
        (snapshot, classified, (ReviewDecision(PurePosixPath("missing.txt"), "skip"),)),
        (snapshot, classified, (ReviewDecision(relative, "skip"),) * 2),
        (snapshot, classified, (ReviewDecision(relative, "approve_pending"),)),
        (snapshot, classified, (ReviewDecision(relative, "skip", "python"),)),
        (snapshot, classified, (ReviewDecision(relative, "override", "missing", None, "课件"),)),
        (snapshot, classified, (ReviewDecision(relative, "override", "python", 100, "课件"),)),
        (snapshot, classified, (ReviewDecision(relative, "override", "python", 2, "不存在的类型"),)),
    ]
    for current, results, decisions in cases:
        with pytest.raises(PlanError):
            build_plan(current, results, decisions, output, rules)
    assert not output.exists()


def test_output_cannot_equal_or_descend_from_source(tmp_path, rules):
    source = make_files(tmp_path / "source", {"Python_作业.txt": b"one"})
    for output in (source, source / "nested" / "output"):
        with pytest.raises(PlanError, match="源目录之外"):
            make_plan(source, output, rules)
    assert list(source.iterdir()) == [source / "Python_作业.txt"]
    ancestor_plan = make_plan(source, tmp_path, rules)
    assert ancestor_plan.output_root == tmp_path


@pytest.mark.parametrize("name", [
    "../escape.txt", "/escape.txt", "C:/escape.txt", r"dir\escape.txt", "dir/NUL.txt", "dir/COM¹.txt",
    "dir/aux .txt", "dir/name.", "dir/name ", "dir/name:stream", "dir/\u0001name", "dir/" + "a" * 256,
])
def test_validation_rejects_unsafe_target_without_creating_outputs(tmp_path, rules, name):
    source = make_files(tmp_path / "source", {"Python_作业.txt": b"one"})
    plan = make_plan(source, tmp_path / "output", rules)
    invalid = replace(plan, items=(replace(plan.items[0], target_relative_path=PurePosixPath(name)),))
    assert validate_plan(invalid)
    with pytest.raises(ExecutionError, match="计划无效"):
        execute(invalid)
    assert not plan.output_root.exists()


def test_source_mapping_and_plan_structure_reject_tampering(tmp_path, rules):
    source = make_files(tmp_path / "source", {"Python_作业.txt": b"one", "未命名.txt": b"two"})
    snapshot, classified = scan_snapshot(source, rules)
    output = tmp_path / "output"
    foreign = replace(snapshot.files[0], source_path=tmp_path / "elsewhere.txt")
    with pytest.raises(PlanError, match="源绝对路径"):
        build_plan(replace(snapshot, files=(foreign, *snapshot.files[1:])), classified, (), output, rules)
    plan = build_plan(snapshot, classified, (), output, rules)
    copy, held = plan.items
    bad_items = (
        (replace(copy, source_sha256="0"), held), (held, copy),
        (copy, replace(held, action="copy", target_relative_path=copy.target_relative_path, source_sha256=copy.source_sha256)),
        (replace(copy, duplicate_of=held.file.relative_path, action="skip_duplicate"), held),
        (replace(copy, file=replace(copy.file, source_path=copy.file.source_path.with_name("python_作业.txt"))), held),
    )
    for items in bad_items:
        assert validate_plan(replace(plan, items=items))
    assert not output.exists()


def test_removed_or_new_mtime_and_same_metadata_content_change_are_per_item_failures(tmp_path, rules):
    names = [f"{letter}_Python_作业.txt" for letter in "abcd"]
    source = make_files(tmp_path / "source", {name: b"same" for name in names})
    plan = make_plan(source, tmp_path / "output", rules)
    (source / names[0]).unlink()
    (source / names[1]).write_bytes(b"new and longer")
    unchanged_metadata = source / names[2]
    original = unchanged_metadata.stat()
    unchanged_metadata.write_bytes(b"edit")
    os.utime(unchanged_metadata, ns=(original.st_atime_ns, original.st_mtime_ns))
    assert unchanged_metadata.stat().st_mtime_ns == original.st_mtime_ns
    before = file_state(source)
    result = execute(plan)
    assert result.status == "partial_failure"
    assert [record.error_code for record in result.records] == [
        "SOURCE_MISSING", "SOURCE_CHANGED", "SOURCE_CHANGED", None,
    ]
    assert [record.status for record in result.records] == ["failed", "failed", "failed", "copied"]
    assert all(not target_path(result.run_dir, record.item).exists() for record in result.records[:3])
    assert target_path(result.run_dir, result.records[-1].item).read_bytes() == b"same"
    assert file_state(source) == before and load_run(result.run_dir) == result


@pytest.mark.skipif(os.name != "nt", reason="Windows 独占文件句柄用例")
def test_real_unreadable_source_continues_other_items(tmp_path, rules):
    import _winapi

    source = make_files(tmp_path / "source", {"a_Python_作业.txt": b"locked", "b_Python_作业.txt": b"ok"})
    plan = make_plan(source, tmp_path / "output", rules)
    handle = _winapi.CreateFile(str(plan.items[0].file.source_path), _winapi.GENERIC_WRITE, 0, 0,
                                _winapi.OPEN_EXISTING, 0, 0)
    try:
        result = execute(plan)
    finally:
        _winapi.CloseHandle(handle)
    assert result.status == "partial_failure"
    failed, good = result.records
    assert failed.status == "failed" and failed.error_code == "SOURCE_UNREADABLE"
    assert good.status == "copied" and target_path(result.run_dir, good.item).read_bytes() == b"ok"


def test_preexisting_target_is_preserved_and_later_files_copy(tmp_path, rules):
    source = make_files(tmp_path / "source", {f"{name}_Python_作业.txt": name.encode() for name in "abc"})
    plan = make_plan(source, tmp_path / "output", rules)

    def occupy_second(record):
        if record.item == plan.items[0]:
            run_dir, = plan.output_root.iterdir()
            target = target_path(run_dir, plan.items[1])
            target.write_bytes(b"incumbent")

    result = execute(plan, on_progress=occupy_second)
    assert results_by_status(result) == {"copied": 2, "failed": 1}
    assert result.records[1].error_code == "TARGET_EXISTS"
    assert target_path(result.run_dir, plan.items[1]).read_bytes() == b"incumbent"
    assert target_path(result.run_dir, plan.items[2]).read_bytes() == b"c"
    assert load_run(result.run_dir) == result


def test_atomic_publish_does_not_overwrite_target_created_after_final_check(tmp_path, rules, monkeypatch):
    source = make_files(tmp_path / "source", {"Python_作业.txt": b"source"})
    plan = make_plan(source, tmp_path / "output", rules)
    publish = executor._publish_new

    def race(staged, target):
        target.write_bytes(b"won the race")
        publish(staged, target)

    monkeypatch.setattr(executor, "_publish_new", race)
    result = execute(plan)
    assert result.records[0].error_code == "TARGET_EXISTS"
    assert target_path(result.run_dir, plan.items[0]).read_bytes() == b"won the race"
    assert not list(result.run_dir.rglob("*.tmp"))


def test_corrupt_copy_is_never_published_and_temp_is_removed(tmp_path, rules, monkeypatch):
    source = make_files(tmp_path / "source", {"Python_作业.txt": b"source"})
    plan = make_plan(source, tmp_path / "output", rules)
    monkeypatch.setattr(shutil, "copyfileobj", lambda source, target: target.write(b"broken"))
    result = execute(plan)
    assert result.records[0].error_code == "COPY_MISMATCH"
    assert not target_path(result.run_dir, plan.items[0]).exists()
    assert not list(result.run_dir.rglob("*.tmp"))
    assert (source / "Python_作业.txt").read_bytes() == b"source"


def test_duplicate_is_not_skipped_when_primary_fails_or_target_changes(tmp_path, rules):
    source = make_files(tmp_path / "source", {"a/Python_作业.txt": b"content", "b/Python_作业.txt": b"content"})
    plan = make_plan(source, tmp_path / "output", rules)

    def change_target(record):
        if record.status == "copied":
            run_dir, = plan.output_root.iterdir()
            target_path(run_dir, record.item).write_bytes(b"changed by another writer")

    changed = execute(plan, on_progress=change_target)
    assert changed.records[1].error_code == "DUPLICATE_TARGET_CHANGED"
    plan.items[0].file.source_path.unlink()
    failed = execute(plan)
    assert [record.error_code for record in failed.records] == ["SOURCE_MISSING", "DUPLICATE_TARGET_UNAVAILABLE"]
    assert load_run(failed.run_dir) == failed


def test_repeated_and_concurrent_execution_creates_independent_runs(tmp_path, rules):
    source = make_files(tmp_path / "source", {"Python_作业.txt": b"course"})
    output = tmp_path / "output"
    output.mkdir()
    incumbent = output / "keep.txt"
    incumbent.write_bytes(b"previous")
    before = file_state(source)
    plan = make_plan(source, output, rules)
    first = execute(plan)
    old_run = file_state(first.run_dir)
    with ThreadPoolExecutor(max_workers=2) as pool:
        second, third = pool.map(execute, (plan, plan))
    assert len({first.run_dir, second.run_dir, third.run_dir}) == 3
    assert file_state(first.run_dir) == old_run and file_state(source) == before
    assert incumbent.read_bytes() == b"previous"
    for result in (first, second, third):
        assert result.status == "completed" and load_run(result.run_dir) == result
        assert target_path(result.run_dir, plan.items[0]).read_bytes() == b"course"


@pytest.mark.skipif(os.name != "nt", reason="Windows 目录联接用例")
def test_junctions_in_roots_and_after_preview_cannot_redirect_copies(tmp_path, rules):
    import _winapi

    source = make_files(tmp_path / "source", {"nested/Python_作业.txt": b"intended"})
    outside = make_files(tmp_path / "outside", {"Python_作业.txt": b"keep"})
    before = file_state(outside)
    output = tmp_path / "output"
    linked_output = tmp_path / "linked-output"
    _winapi.CreateJunction(str(outside), str(linked_output))
    with pytest.raises(PlanError, match="链接和重解析点"):
        make_plan(source, linked_output / "deeper", rules)
    plan = make_plan(source, output, rules)
    _winapi.CreateJunction(str(outside), str(output))
    with pytest.raises(ExecutionError, match="链接和重解析点"):
        execute(plan)

    plan = replace(plan, output_root=tmp_path / "safe-output")
    (source / "nested").rename(tmp_path / "moved-input")
    _winapi.CreateJunction(str(outside), str(source / "nested"))
    failed = execute(plan)
    assert failed.records[0].error_code == "SOURCE_UNSAFE"
    assert file_state(outside) == before


@pytest.mark.skipif(os.name != "nt", reason="Windows 目录联接用例")
def test_junction_inserted_in_run_materials_is_rejected(tmp_path, rules):
    import _winapi

    source = make_files(tmp_path / "source", {"a_Python_第1章_作业.txt": b"one", "b_Python_第2章_作业.txt": b"two"})
    outside = make_files(tmp_path / "outside", {"keep.txt": b"keep"})
    plan = make_plan(source, tmp_path / "output", rules)
    before = file_state(outside)

    def redirect_second(record):
        if record.item == plan.items[0]:
            run_dir, = plan.output_root.iterdir()
            _winapi.CreateJunction(str(outside), str(run_dir / "materials" / "Python" / "第02章"))

    result = execute(plan, on_progress=redirect_second)
    assert result.records[0].status == "copied"
    assert result.records[1].error_code == "TARGET_UNSAFE"
    assert file_state(outside) == before


@pytest.mark.skipif(os.name != "nt", reason="Windows 目录句柄用例")
def test_run_directory_guard_blocks_renaming_an_ancestor(tmp_path, rules):
    source = make_files(tmp_path / "source", {"Python_作业.txt": b"one"})
    plan = make_plan(source, tmp_path / "output", rules)
    moved = tmp_path / "moved-output"

    def try_rename(_record):
        with pytest.raises(PermissionError):
            plan.output_root.rename(moved)

    result = execute(plan, on_progress=try_rename)
    assert result.status == "completed" and not moved.exists()
    assert load_run(result.run_dir) == result


def test_cancellation_is_between_items_preserving_skips_and_holds(tmp_path, rules):
    source = make_files(tmp_path / "source", {
        "a_Python_作业.txt": b"1", "b_待确认.txt": b"2", "c_Python_作业.txt": b"3", "d_Python_作业.txt": b"4",
    })
    decisions = (ReviewDecision(PurePosixPath("c_Python_作业.txt"), "skip"),)
    plan = make_plan(source, tmp_path / "output", rules, decisions)
    progress = []

    def on_progress(record):
        run_dir, = plan.output_root.iterdir()
        manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["records"][len(progress)]["status"] == record.status
        progress.append(record)

    result = execute(plan, on_progress=on_progress, should_cancel=lambda: bool(progress))
    assert result.status == "cancelled"
    assert [record.status for record in result.records] == ["copied", "held_review", "skipped_user", "cancelled"]
    assert target_path(result.run_dir, plan.items[0]).exists()
    assert not target_path(result.run_dir, plan.items[-1]).exists()
    assert load_run(result.run_dir) == result


def test_manifest_write_failure_stops_following_items_and_leaves_diagnostic(tmp_path, rules, monkeypatch):
    source = make_files(tmp_path / "source", {"a_Python_作业.txt": b"first", "b_Python_作业.txt": b"second"})
    plan = make_plan(source, tmp_path / "output", rules)
    real_write = executor._write_run_manifest

    def failed_write(*args, initial=False):
        if not initial:
            raise PermissionError("模拟磁盘拒绝更新清单")
        return real_write(*args, initial=initial)

    monkeypatch.setattr(executor, "_write_run_manifest", failed_write)
    with pytest.raises(ExecutionError, match="已提交文件可能尚未写入"):
        execute(plan)
    run_dir, = plan.output_root.iterdir()
    assert target_path(run_dir, plan.items[0]).read_bytes() == b"first"
    assert not target_path(run_dir, plan.items[1]).exists()
    data = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert data["status"] == "running" and {record["status"] for record in data["records"]} == {"planned"}
    with pytest.raises(ManifestError, match="尚无终态"):
        load_run(run_dir)


@pytest.mark.parametrize("paths, statuses", [({}, {}), ({"x.txt": b"pending"}, {"held_review": 1})])
def test_empty_or_all_pending_run(tmp_path, rules, paths, statuses):
    source = make_files(tmp_path / "source", paths)
    plan = make_plan(source, tmp_path / "output", rules)
    result = execute(plan)
    assert result.status == "completed" and results_by_status(result) == statuses
    assert list((result.run_dir / "materials").iterdir()) == []
    assert load_run(result.run_dir) == result


def test_preview_codec_refuses_overwrite_and_writes_only_requested_file(tmp_path, rules):
    source = make_files(tmp_path / "source", {"Python_作业.txt": b"one"})
    plan = make_plan(source, tmp_path / "output", rules)
    preview = tmp_path / "预览.json"
    save_plan(preview, plan)
    assert load_plan(preview) == plan and not plan.output_root.exists()
    preview_bytes = preview.read_bytes()
    with pytest.raises(ManifestError, match="无法导出计划"):
        save_plan(preview, plan)
    with pytest.raises(ManifestError, match="源目录之外"):
        save_plan(source / "预览.json", plan)
    assert not (source / "预览.json").exists() and preview.read_bytes() == preview_bytes
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("mutation", ["version", "unknown", "escape", "empty_segment", "digest", "size_boolean", "duplicate_key"])
def test_imported_preview_uses_schema_and_structure_gate(tmp_path, rules, mutation):
    source = make_files(tmp_path / "source", {"Python_作业.txt": b"one"})
    plan = make_plan(source, tmp_path / "output", rules)
    preview = tmp_path / "preview.json"
    save_plan(preview, plan)
    payload = json.loads(preview.read_text(encoding="utf-8"))
    item = payload["items"][0]
    if mutation == "version":
        payload["schema_version"] = 2
    elif mutation == "unknown":
        payload["unknown"] = True
    elif mutation == "escape":
        item["target_relative_path"] = "../elsewhere"
    elif mutation == "empty_segment":
        item["target_relative_path"] = item["target_relative_path"].replace("/", "//", 1)
    elif mutation == "digest":
        item["source_sha256"] = None
    elif mutation == "size_boolean":
        item["file"]["size_bytes"] = True
    document = json.dumps(payload, ensure_ascii=False)
    if mutation == "duplicate_key":
        document = '{"schema_version": 1, ' + document[1:]
    preview.write_text(document, encoding="utf-8")
    with pytest.raises(ManifestError):
        load_plan(preview)
    assert not plan.output_root.exists()


def test_manifest_fixed_fixture_can_move_and_flags_invalid_terminal_data(tmp_path):
    document = json.loads(FIXTURE.read_text(encoding="utf-8"))
    if os.name != "nt":
        for name in ("source_root", "output_root"):
            document[name] = document[name].removeprefix("C:")
        for record in document["records"]:
            file = record["item"]["file"]
            file["source_path"] = file["source_path"].removeprefix("C:")
    original = tmp_path / "original-run"
    original.mkdir()
    (original / "manifest.json").write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    migrated = original.rename(tmp_path / "migrated-run")
    result = load_run(migrated)
    assert result.run_dir == migrated and result.run_id == "run_20261128T000000_fixture"
    assert result.status == "partial_failure"
    assert results_by_status(result) == {"copied": 2, "skipped_duplicate": 1, "held_review": 1, "failed": 1}
    assert any(record.item.target_relative_path.parts[0] == "待确认" for record in result.records if record.status == "copied")
    for replacement in ({"status": "completed"}, {"schema_version": 2}):
        (migrated / "manifest.json").write_text(json.dumps({**document, **replacement}), encoding="utf-8")
        with pytest.raises(ManifestError):
            load_run(migrated)
    document["records"][0]["target_sha256"] = "0" * 64
    (migrated / "manifest.json").write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ManifestError, match="校验值"):
        load_run(migrated)


def cli(tmp_path, *args):
    return subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "main.py"), *map(str, args)],
                          cwd=tmp_path, capture_output=True, encoding="utf-8", timeout=20)


def test_cli_dry_run_export_confirmation_and_real_execution(tmp_path, rules):
    source = make_files(tmp_path / "source", {"Python_作业.txt": b"course", "未命名.txt": b"pending"})
    before = file_state(source)
    output = tmp_path / "output"
    arguments = ("plan", "--source", source, "--output", output)
    dry_run = cli(tmp_path, *arguments)
    assert dry_run.returncode == 0 and "待确认留置 1" in dry_run.stdout
    assert [path.name for path in tmp_path.iterdir()] == ["source"]
    decisions = tmp_path / "decisions.json"
    decisions.write_text(json.dumps([{"relative_path": "未命名.txt", "action": "approve_pending"}],
                                   ensure_ascii=False), encoding="utf-8")
    preview = tmp_path / "preview.json"
    exported = cli(tmp_path, *arguments, "--decisions", decisions, "--save-plan", preview)
    assert exported.returncode == 0 and preview.is_file() and not output.exists()
    apply = ("apply", "--plan-file", preview)
    assert cli(tmp_path, *apply).returncode == 2 and not output.exists()
    imported = cli(tmp_path, *apply, "--dry-run")
    assert imported.returncode == 0 and "拟复制 2" in imported.stdout and not output.exists()
    applied = cli(tmp_path, *apply, "--yes")
    assert applied.returncode == 0 and "运行状态 · completed" in applied.stdout
    run_dir, = output.iterdir()
    assert results_by_status(load_run(run_dir)) == {"copied": 2}
    assert (run_dir / "materials/待确认/未识别课程/未命名.txt").read_bytes() == b"pending"
    assert file_state(source) == before
