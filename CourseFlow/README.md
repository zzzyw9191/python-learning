# CourseFlow

面向《Python 编程》课程设计的本地课程资料整理与管理助手。Phase 0 已通过用户验收。Phase 1 的规则加载、只读扫描和分类以及 Phase 2 的预览、安全复制和运行清单已通过报告级验收。规则、阶段边界与测试证据见 [项目规格](docs/PROJECT_SPEC.md)、[路线图](docs/ROADMAP.md)、[架构](docs/ARCHITECTURE.md)、[进度](docs/PROGRESS.md) 和 [来源](docs/SOURCES.md)。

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

`requirements.txt` 是运行依赖，`requirements-dev.txt` 额外安装 pytest。检查脚本实际创建并关闭一个隐藏的 Tk/ttk 窗口，使用 NumPy 和 Matplotlib 在内存生成含中文标签的 PNG。各阶段独立测试位于 `tests/test_phase0.py`、`tests/test_phase1.py` 和 `tests/test_phase2.py`。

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

## 预览、确认和复制

沿用上面的合成 `$sampleRoot`。先查看只读计划。需要执行时，显式导出一个源目录之外的新 JSON，复核它后确认执行。

```powershell
$outputRoot = "$sampleRoot-output"
$planFile = "$sampleRoot-preview.json"
& '.\.venv\Scripts\python.exe' -X utf8 main.py plan --source $sampleRoot --output $outputRoot
& '.\.venv\Scripts\python.exe' -X utf8 main.py plan --source $sampleRoot --output $outputRoot --save-plan $planFile
& '.\.venv\Scripts\python.exe' -X utf8 main.py apply --plan-file $planFile --dry-run
& '.\.venv\Scripts\python.exe' -X utf8 main.py apply --plan-file $planFile --yes
```

`plan` 默认只读，`--save-plan` 只创建显式指定的预览 JSON。`apply --dry-run` 校验并显示已保存的计划。`apply --yes` 重新检查源文件和目标路径，在输出根下创建独立 `run_*`，包含 `materials/`、`manifest.json` 和 `run.log`。重复确认会创建另一个运行目录。单项失败时继续处理其他项并记录原因，目标已占用时保留占用文件。执行中按 Ctrl+C 会请求在当前文件处理完后取消剩余复制。

默认留置待确认项。如需人工处理，可给 `plan` 传入 `--decisions` 指定 UTF-8 JSON 文件。示例使用样例中的 S05、S06、S16。

```json
[
  {"relative_path": "Python_期末复习.pdf", "action": "skip"},
  {"relative_path": "未命名文档.pdf", "action": "approve_pending"},
  {"relative_path": "第03章_笔记.md", "action": "override", "course_id": "python", "unit_number": 3, "material_type": "笔记"}
]
```

人工修正需要给出有效课程、资料类型和编号。选择未识别章节时，把 `unit_number` 明确设为 `null`。`approve_pending` 将该项复制到 `待确认/`，保留待确认状态。计划 JSON 与运行清单含绝对溯源路径，合成样例以外的实际运行文件应保留在本地。
