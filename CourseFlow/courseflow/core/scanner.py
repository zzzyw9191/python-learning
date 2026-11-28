"""只读枚举文件元数据，在进入目录前应用排除规则。"""

import os
import stat
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Literal

from courseflow.core.models import FileRecord, ScanNotice, ScanOptions


class ScanError(ValueError):
    """无法安全地开始扫描所选源目录。"""


_PROTECTED_DIRS = frozenset({".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache"})

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _get_attributes = ctypes.WinDLL("kernel32", use_last_error=True).GetFileAttributesW
    _get_attributes.argtypes = (wintypes.LPCWSTR,)
    _get_attributes.restype = wintypes.DWORD


def _directory_attributes(path: Path) -> tuple[bool, bool]:
    """返回是否为目录、是否为链接或重解析点。"""
    if os.name == "nt" and path != Path(path.anchor):
        # Windows lstat 可能解析非名称替代类型的重解析点。
        attributes = _get_attributes(str(path))
        if attributes == 0xFFFFFFFF:
            raise ctypes.WinError(ctypes.get_last_error())
        return (bool(attributes & stat.FILE_ATTRIBUTE_DIRECTORY),
                bool(attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT))
    info = path.lstat()
    return stat.S_ISDIR(info.st_mode), _is_link(info)


def _is_link(info: os.stat_result) -> bool:
    attributes = getattr(info, "st_file_attributes", 0)
    return stat.S_ISLNK(info.st_mode) or bool(attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _entry_kind(info: os.stat_result) -> Literal["file", "directory", "unknown"]:
    attributes = getattr(info, "st_file_attributes", 0)
    if stat.S_ISDIR(info.st_mode) or attributes & stat.FILE_ATTRIBUTE_DIRECTORY:
        return "directory"
    if stat.S_ISREG(info.st_mode):
        return "file"
    return "unknown"


def _verified_root(root: Path) -> Path:
    root = root.absolute()
    try:
        # 按组件检查，避免用户选到联接或链接之下的正常目录。
        for directory in (*reversed(root.parents), root):
            is_directory, is_link = _directory_attributes(directory)
            if is_link:
                raise ScanError(f"源目录路径经过链接或重解析点：{directory}")
            if not is_directory:
                raise ScanError(f"源目录路径不是目录：{directory}")
        return root.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ScanError(f"无法访问源目录 {root}（{exc}）") from exc


def scan(root: Path, options: ScanOptions) -> Iterator[FileRecord | ScanNotice]:
    """产出文件或诊断，根目录错误中止，子项错误保留为诊断。"""
    root = _verified_root(root)
    try:
        excluded_paths = tuple(path.resolve() for path in (options.project_root, *options.excluded_paths))
    except (OSError, RuntimeError) as exc:
        raise ScanError(f"无法解析扫描排除路径（{exc}）") from exc
    if any(root.is_relative_to(path) for path in excluded_paths):
        raise ScanError(f"源目录位于项目或排除路径内：{root}")
    if _PROTECTED_DIRS.intersection(part.casefold() for part in root.parts):
        raise ScanError(f"源目录位于受保护的环境、版本控制或缓存目录内：{root}")

    excluded_dirs = _PROTECTED_DIRS | {name.casefold() for name in options.excluded_dir_names}
    ignored_prefixes = tuple(prefix.casefold() for prefix in options.ignored_name_prefixes)
    ignored_suffixes = {suffix.lower() for suffix in options.ignored_suffixes}
    allowed_suffixes = options.allowed_suffixes
    allowed = None if allowed_suffixes is None else {suffix.lower() for suffix in allowed_suffixes}
    directories = [(root, PurePosixPath("."))]
    while directories:
        directory, relative_dir = directories.pop()
        try:
            is_directory, is_link = _directory_attributes(directory)
            if is_link:
                if directory == root:
                    raise ScanError(f"源目录已变为链接或重解析点：{root}")
                yield ScanNotice(relative_dir, "filtered", "directory", "REPARSE_POINT", "跳过链接或重解析点")
                continue
            if not is_directory:
                raise NotADirectoryError(f"扫描期间目录已变更：{directory}")
            with os.scandir(directory) as entries:
                for entry in entries:
                    path = directory / entry.name
                    relative = relative_dir / entry.name
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError as exc:
                        yield ScanNotice(relative, "error", "unknown", "ENTRY_UNREADABLE", f"无法读取元数据（{exc}）")
                        continue

                    kind = _entry_kind(info)
                    if _is_link(info):
                        yield ScanNotice(relative, "filtered", kind, "REPARSE_POINT", "跳过链接或重解析点")
                    elif kind == "directory":
                        if path in excluded_paths or entry.name.casefold() in excluded_dirs:
                            yield ScanNotice(relative, "filtered", kind, "DIR_EXCLUDED", "按路径或目录名排除，未扫描后代")
                        elif options.recursive:
                            directories.append((path, relative))
                    elif kind == "file":
                        suffix = path.suffix.lower()
                        if entry.name.casefold().startswith(ignored_prefixes):
                            yield ScanNotice(relative, "filtered", kind, "NAME_PREFIX", "文件名命中忽略前缀")
                        elif suffix in ignored_suffixes:
                            yield ScanNotice(relative, "filtered", kind, "SUFFIX_IGNORED", "扩展名命中忽略规则")
                        elif allowed is not None and suffix not in allowed:
                            yield ScanNotice(relative, "filtered", kind, "SUFFIX_NOT_ALLOWED", "扩展名不在允许列表内")
                        else:
                            yield FileRecord(path, relative, info.st_size, info.st_mtime_ns, suffix)
                    else:
                        yield ScanNotice(relative, "filtered", kind, "NOT_REGULAR", "跳过非普通文件")
        except OSError as exc:
            if directory == root:
                raise ScanError(f"无法读取源目录 {root}（{exc}）") from exc
            yield ScanNotice(relative_dir, "error", "directory", "DIR_UNREADABLE", f"无法读取子目录（{exc}）")
