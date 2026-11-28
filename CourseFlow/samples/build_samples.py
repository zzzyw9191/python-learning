"""把仓库中的固定样例写入调用方指定的新目录。"""

import argparse
import csv
from pathlib import Path, PurePosixPath, PureWindowsPath


def read_cases() -> list[dict[str, str]]:
    with Path(__file__).with_name("expected.csv").open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def build_samples(destination: Path) -> None:
    cases = read_cases()
    paths = [PurePosixPath(case["path"]) for case in cases]
    for path in paths:
        if not path.parts or path.is_absolute() or ".." in path.parts:
            raise ValueError(f"样例路径越界：{path}")
        if "\\" in path.as_posix() or PureWindowsPath(path.as_posix()).drive:
            raise ValueError(f"样例路径必须为 POSIX 格式的相对路径：{path}")

    destination.mkdir()
    for path, case in zip(paths, cases, strict=True):
        target = destination.joinpath(*path.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as file:
            file.write((case["content"] + "\n").encode("utf-8"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="尚不存在的目录，其父目录必须已存在")
    build_samples(parser.parse_args().destination)
