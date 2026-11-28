"""检查 CourseFlow 独立虚拟环境、Tk/ttk 和中文绘图。"""

from io import BytesIO
import os
import sys
from tempfile import TemporaryDirectory
import warnings


def main() -> None:
    if sys.version_info[:2] != (3, 13) or sys.prefix == sys.base_prefix:
        raise SystemExit("请使用项目 Python 3.13 虚拟环境，安装方法见 README.md。")

    import tkinter as tk
    from tkinter import ttk

    import numpy as np
    import pytest

    root = tk.Tk()
    try:
        root.withdraw()
        ttk.Label(root, text="课程资料").pack()
        root.update_idletasks()
        tk_version = root.tk.call("info", "patchlevel")
    finally:
        root.destroy()

    with TemporaryDirectory(prefix="courseflow-mpl-") as cache:
        os.environ["MPLCONFIGDIR"] = cache
        import matplotlib

        matplotlib.use("Agg")
        from matplotlib import font_manager
        from matplotlib.figure import Figure

        available = set(font_manager.get_font_names())
        candidates = ("Microsoft YaHei", "SimHei", "Microsoft JhengHei", "SimSun",
                      "Noto Sans CJK SC")
        font = next((name for name in candidates if name in available), None)
        if font is None:
            raise SystemExit("未找到脚本支持的中文字体，请检查本机中文字体。")

        figure = Figure(figsize=(4, 2))
        axes = figure.subplots()
        counts = np.array([[1, 2], [2, 1]]).sum(axis=0)
        axes.bar(["课件", "笔记"], counts)
        axes.set_title("课程资料统计", fontfamily=font)
        for label in axes.get_xticklabels():
            label.set_fontfamily(font)
        output = BytesIO()
        with warnings.catch_warnings():
            warnings.filterwarnings("error", message=r"Glyph .* missing from font")
            figure.savefig(output, format="png")
        if not output.getvalue().startswith(b"\x89PNG\r\n\x1a\n"):
            raise SystemExit("未生成有效的 PNG 文件头。")

        print(f"Python {sys.version.split()[0]} | {sys.executable}")
        print(f"Tk/ttk {tk_version} | NumPy {np.__version__} | pytest {pytest.__version__}")
        print(f"Matplotlib {matplotlib.__version__} | Agg PNG | 中文字体 {font}")


if __name__ == "__main__":
    main()
