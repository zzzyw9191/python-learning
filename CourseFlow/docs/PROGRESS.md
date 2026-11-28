# CourseFlow 项目进度

## 2026-11-28 · Phase 0

状态为本地工作及验证完成，等待用户验收。Phase 1 尚未开始。

### 本阶段产出

实际工程为 `%USERPROFILE%\Desktop\Python\CourseFlow`，是原 Python 学习仓库下的新目录，也是后续唯一维护目录。指定源目录 `D:\Python_project`、推荐工程目录 `D:\Python_project\CourseFlow` 和原方案中的工程路径均不存在。已读原说明书并核对附图，查看现有仓库、课堂练习与既有虚拟环境。原有学习材料和用户的未跟踪作业保留在原处。

| 新建文件 | 交付内容 |
|---|---|
| `README.md`、`.gitignore`、`requirements.txt`、`requirements-dev.txt`、`pyproject.toml` | 骨架说明、忽略规则、运行与开发依赖、pytest 配置 |
| `docs/PROJECT_SPEC.md`、`docs/ROADMAP.md`、`docs/ARCHITECTURE.md`、`docs/PROGRESS.md`、`docs/SOURCES.md` | 功能优先级、版本差异、阶段验收、接口和来源 |
| `courseflow/__init__.py`、`courseflow/core/__init__.py`、`courseflow/core/models.py`、`config/rules.json` | Python 包骨架、数据契约和版本化配置样例 |
| `samples/README.md`、`samples/expected.csv`、`samples/build_samples.py` | 38 条人工预期、说明与可复现生成器 |
| `scripts/check_env.py`、`tests/test_phase0.py` | 环境自检及六项基础测试 |

另生成项目本地 `.venv` 及运行缓存，已排除在 Git 之外。扫、分、复制和 GUI 均处于后续阶段。

### 本地核验记录

| 实际执行的命令或检查 | 结果 |
|---|---|
| `Get-Item -LiteralPath`、`Get-ChildItem`、`rg --files --hidden`、`git ls-files` | 检查指定路径、工作区及相关资料位置。D 盘存在，指定目录不存在，原说明书和 Idea B 图可访问，未找到原评分课件 |
| `python --version`、`py -0p`、`py -3.12 --version` | 默认 Python 3.13.15，另有 3.12.10。两个解释器均实测可创建并关闭 Tk 窗口，Tcl/Tk 为 8.6.15 |
| `python -m pip --version`、`py -3.12 -m pip show numpy matplotlib pytest`、`py -3.13 -m pip show numpy matplotlib pytest`、读取 `course_2026/.venv/pyvenv.cfg` 并用 `importlib.metadata` 复核既有环境 | 全局 3.12/3.13 均未安装三项依赖。未发现正在激活的 venv 或 conda。课堂旧环境用 Python 3.13.15，有 NumPy 2.5.3、Matplotlib 3.11.2，缺 pytest |
| `py -3.13 -m venv .venv` | 建立隔离环境，独立于全局解释器与原课堂环境 |
| 项目解释器执行 `-m pip --no-color install --disable-pip-version-check -r requirements-dev.txt` | 默认 PyPI 的文件下载端点连接重置和超时，首次安装失败 |
| 项目解释器执行 `-X utf8 -m pip --no-color install --disable-pip-version-check --retries 1 --timeout 10 --index-url https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple -r requirements-dev.txt` | 一次性切换下载源后成功，未改 pip 配置。直接依赖为 NumPy 2.2.6、Matplotlib 3.10.8、pytest 8.4.2 |
| 项目解释器执行 `-m pip check` | 通过，未发现依赖冲突 |
| 项目解释器执行 `-X utf8 scripts/check_env.py` | 通过。Python 3.13.15、Tk/ttk 8.6.15。使用 Microsoft YaHei 在内存生成 Agg PNG，无缺字警告 |
| 项目解释器执行 `-X utf8 -m pytest -q` | 补充并行规划后复测为 `6 passed in 0.23s`。验证样例配置、标注结构、生成复现、已有目录保护、同名内容差异及记录路径 |
| 项目解释器执行 `-X utf8 -m compileall -q courseflow scripts samples tests` | 通过 |
| 项目解释器执行 `-X utf8 samples/build_samples.py $sampleDestination`，用 `Get-ChildItem -File -Recurse -Force` 计数 | 在独立临时目录实际生成 38 个文件。另从人工标注表交叉核算单层记录数、计划计数和矩阵格数，无业务引擎结果 |
| `git status --short --branch --untracked-files=all`、`git ls-files --others --exclude-standard -- .`、`git diff --check`、`git check-ignore -v` | 工程有 19 个新文件，仓库原有未跟踪作业仍在原处。确认虚拟环境、pytest 缓存、生成样例目录和输出已忽略 |
| 项目解释器执行临时 Markdown 检查 | 7 份 Markdown 文件的表格格式及 20 个相对链接通过。路线图检查确认 6 批、12 项任务 |

### GitHub 同步范围

本阶段使用现有 Python 学习仓库，路径为 `CourseFlow/`，分支为 `main`。GitHub CLI 确认当前账号为仓库管理员，默认分支为 `main`。提交前已核对本地和远端均指向 `bd3c1c28975e48108f1602e621368f3d532752f1`，暂存区起初为空。[现有 GitHub 仓库](https://github.com/zzzyw9191/python-learning)

新增的子项目忽略规则覆盖开发环境、缓存、输出、个人资料目录、个人规则、凭据文件及私钥。使用 `git check-ignore -v` 验证 14 条代表路径，公开样例只包含合成文件名、内容标记与人工期望。提交和远端 HEAD 的核验结果见 Phase 0 阶段报告。

### 六批开发规划补充

保留 Phase 0–7 的验收记录。按六批安排依赖和独立 worktree，Phase 5 分为框架、三个业务页和集成五项。路线图记录各阶段的输入、输出、文件范围与批次合并关卡。架构文档补充执行结果、规则、运行清单、资料 CSV 与并行页的模拟输入。当前只更新规划，各并行阶段尚未启动。[路线图](ROADMAP.md) · [架构](ARCHITECTURE.md)

### 关键决定与未决项

- 使用当前工作区内的 CourseFlow 和独立 Python 3.13 环境，便于验收且保留原学习仓库内容。取得真实源路径后可直接配置，无须将工程放进源目录。
- 以递归、分维度父目录证据和待确认代替较宽松的自动推断。保留单层扫描、显式单课程和数字前缀开关。P0 为基本闭环，P1 为最终版必交增强，P2 为可选。
- 将不可变计划、人工决策和执行终态显式入数据契约，便于同一套核心兼容 CLI、三页面 GUI、统计和检索。输出与源隔离，正式覆盖只来自声明的组合与成功结果。
- 评分、汇报时间、组员人数和提交格式仍有待官方材料核对。当前可引用评分细则仅来自原项目说明书，详见 [来源](SOURCES.md) 与 [规格](PROJECT_SPEC.md)。
- 真实课件目录与预期章节范围尚未确认，样例的规则和覆盖分母不可直接套用。Windows 复制提交、真实资料运行、其他电脑复现、正式 GUI 及分类实验属于后续阶段。

### Phase 0 逐项自查

| 验收项 | 结果 |
|---|---|
| 检查本地路径、现有项目、解释器和虚拟环境 | 已完成。记录缺失路径并使用当前工作区独立工程 |
| 核对原说明书、附图和可访问的课程考核材料 | 已核对可访问材料。评分原件、正式人数、汇报安排与提交格式待复核 |
| 建立骨架与五份要求文档 | 已完成 |
| 记录需求差异和 P0/P1/P2 | 已完成，待用户确认冻结 |
| 定义数据接口和 JSON 规则结构 | 已完成，接口文档与数据类已建立 |
| 独立样例和人工预期可重现 | 已完成，38 个文件实际生成 |
| 建立环境检查与测试框架 | 已完成，依赖、Tk/ttk、中文绘图、编译和六项测试通过 |
| 定义每个阶段的产出、测试和验收，停在 Phase 0 | 已完成，Phase 1 尚未开始 |

用户验收并确认规格后，Phase 1 建议仅用隔离样例实现规则校验、扫描和分类。真实目录验证等待用户指出可读路径和可使用范围，评分细则等待原课件或课程通知。
