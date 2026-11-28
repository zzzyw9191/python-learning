# CourseFlow

面向《Python 编程》课程设计的本地课程资料整理与管理助手。当前里程碑为 Phase 0，等待用户验收。规则、阶段边界与测试证据见 [项目规格](docs/PROJECT_SPEC.md)、[路线图](docs/ROADMAP.md)、[架构](docs/ARCHITECTURE.md)、[进度](docs/PROGRESS.md) 和 [来源](docs/SOURCES.md)。

在 Python 学习仓库的 `CourseFlow/` 子目录维护项目。仓库中的样例由固定标注表生成。真实资料和输出可放在工作副本之外，工程的 `input/`、`materials/`、`output/` 等本地目录已忽略。个人规则可保存为 `config/rules.local.json`。

## 建立并检查环境

在本工程目录打开 Windows PowerShell。当前实测基线为 Python 3.13.15。已有本工程 `.venv` 时，可直接使用其中的解释器。

```powershell
py -0p
py -3.13 -m venv .venv
& '.\.venv\Scripts\python.exe' -m pip install -r requirements-dev.txt
& '.\.venv\Scripts\python.exe' -m pip check
& '.\.venv\Scripts\python.exe' -X utf8 scripts/check_env.py
& '.\.venv\Scripts\python.exe' -X utf8 -m pytest -q
```

`requirements.txt` 是运行依赖，`requirements-dev.txt` 额外安装 pytest。检查脚本实际创建并关闭一个隐藏的 Tk/ttk 窗口，使用 NumPy 和 Matplotlib 在内存生成含中文标签的 PNG。当前 pytest 覆盖规则样例结构、人工期望表、样例生成与数据契约基础行为。

## 生成独立样例

```powershell
$sampleRoot = Join-Path ([IO.Path]::GetTempPath()) ('courseflow-samples-' + [Guid]::NewGuid().ToString('N'))
& '.\.venv\Scripts\python.exe' -X utf8 samples/build_samples.py $sampleRoot
Get-ChildItem -LiteralPath $sampleRoot -File -Recurse -Force
```

38 个文件的路径、内容与人工期望见 [样例说明](samples/README.md) 和 [CSV 标注表](samples/expected.csv)。扩展名用于分类用例，文件内容为简短的合成文本。样例生成器要求目标目录尚不存在。
