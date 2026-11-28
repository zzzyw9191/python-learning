# CourseFlow

面向《Python 编程》课程设计的本地课程资料整理与管理助手。Phase 0 已通过用户验收。Phase 1 的规则加载、只读扫描和分类已通过报告级验收。规则、阶段边界与测试证据见 [项目规格](docs/PROJECT_SPEC.md)、[路线图](docs/ROADMAP.md)、[架构](docs/ARCHITECTURE.md)、[进度](docs/PROGRESS.md) 和 [来源](docs/SOURCES.md)。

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

`requirements.txt` 是运行依赖，`requirements-dev.txt` 额外安装 pytest。检查脚本实际创建并关闭一个隐藏的 Tk/ttk 窗口，使用 NumPy 和 Matplotlib 在内存生成含中文标签的 PNG。Phase 1 的独立用例可用 `python -X utf8 -m pytest -q -ra tests/test_phase1.py` 运行。

## 生成独立样例

```powershell
$sampleRoot = Join-Path ([IO.Path]::GetTempPath()) ('courseflow-samples-' + [Guid]::NewGuid().ToString('N'))
& '.\.venv\Scripts\python.exe' -X utf8 samples/build_samples.py $sampleRoot
Get-ChildItem -LiteralPath $sampleRoot -File -Recurse -Force
```

38 个文件的路径、内容与人工期望见 [样例说明](samples/README.md) 和 [CSV 标注表](samples/expected.csv)。扩展名用于分类用例，文件内容为简短的合成文本。样例生成器要求目标目录尚不存在。

## 扫描并查看分类

生成上述样例后，在同一 PowerShell 窗口运行以下命令。

```powershell
& '.\.venv\Scripts\python.exe' -X utf8 main.py scan --source $sampleRoot
& '.\.venv\Scripts\python.exe' -X utf8 main.py scan --source $sampleRoot --no-recursive
```

默认使用工程内的 `config/rules.json`。可用 `--rules <路径>` 指定其他规则。`--output <路径>` 将指定路径排除在扫描之外，扫描时不会创建该目录。每条结果显示源相对路径、课程、章节或周次、类型、分类理由、大小、扩展名、UTC 修改时间以及文件名中的显式日期。默认样例应得到 32 条文件记录，其中 21 条就绪、11 条待确认，另有 2 个过滤文件和 4 个剪枝目录。单层模式应得到 22 条文件记录。
