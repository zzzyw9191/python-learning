# CourseFlow 项目进度

## 2026-11-28 · Phase 2

Phase 1 报告级验收通过。已将 Phase 1 独立提交 `488e462c6ab80eb99cec18df291dfc89cc11233d` 同步到现有 Python 学习仓库的 `main`。GitHub `refs/heads/main` 与本地提交一致后才启动 Phase 2。用户确认 Phase 2 通过 ChatGPT 报告级验收，历史累计结果为 **111 passed、1 skipped、0 failed**。[Phase 1 GitHub 提交](https://github.com/zzzyw9191/python-learning/commit/488e462c6ab80eb99cec18df291dfc89cc11233d)

### 实际修改文件

| 文件 | 实现或更新 |
|---|---|
| `courseflow/core/planner.py` | 将扫描、分类和人工决策关联成只读计划。校验路径边界、按稳定顺序分配重名、判重和计算源哈希，验证导入计划的动作与目标 |
| `courseflow/core/executor.py` | 在独立运行目录复核源和目标、校验临时副本并提交，记录逐项结果、部分失败、取消和运行日志 |
| `courseflow/core/manifest.py` | 读写预览 JSON 与 v1 运行清单，校验字段和执行状态，支持在移动后的运行目录读取终态 |
| `courseflow/config.py`、`main.py` | 从既有规则加载器抽出内部解析入口供快照复用。增加 `plan`、人工决策 JSON、计划导出、`apply --dry-run` 和 `apply --yes` |
| `tests/test_phase2.py`、`tests/fixtures/manifest_v1.json` | 新增独立测试和固定合成 v1 清单。夹具覆盖正式复制、批准待确认、判重、留置和源缺失失败，溯源路径已替换为合成路径 |
| `README.md`、`docs/ARCHITECTURE.md`、`samples/README.md`、`docs/PROGRESS.md` | 更新操作及复跑说明、规则与执行验证记录和归档状态 |

### 设计决定

- 预览和执行以 Phase 0 的 `Plan`、`PlanItem` 和 `RunResult` 等模型衔接，分类沿用 Phase 1。预览默认只读。需要传输计划时显式导出到源目录之外的新 JSON。待确认默认留置，用户批准后仍保留待确认分类。现有 `ReviewDecision` 用空编号表达人工选定无章节。
- 判重仅限相同自然目标名下大小、SHA-256 一致的文件。不同内容使用稳定后缀，避开其他文件的自然名称。执行只在当前运行的原项已成功且目标复核通过时记为重复跳过。重复或并行执行各自创建新运行目录。
- Windows 源文件以只读且不跟随最终链接的方式打开。目录句柄允许同目录写入和提交，并禁止正常重命名或删除工作路径组件。开发中额外关闭目录共享写权限的尝试触发 `WinError 32`，该轮为 19 项通过、25 项失败。恢复共享写权限后正常提交与禁止移动目录的测试均通过。
- 材料写入同目标目录下的临时文件，验证内容并用不覆盖提交发布。已有目标或提交前抢占记作单项失败。清单逐项持久化，清单写入失败会停止后续处理。中断时已发布的副本可能领先于最后一版清单，由错误和运行目录供复核。

### 实测与复跑

在 Windows PowerShell 的 `CourseFlow` 目录执行，使用项目 Python 3.13.15。

```powershell
& '.\.venv\Scripts\python.exe' -X utf8 -m pytest -q -ra tests/test_phase2.py
& '.\.venv\Scripts\python.exe' -X utf8 -m pytest -q -ra tests/test_phase0.py tests/test_phase1.py tests/test_phase2.py
& '.\.venv\Scripts\python.exe' -X utf8 -m compileall -q main.py courseflow scripts samples tests
& '.\.venv\Scripts\python.exe' -m pip check
& '.\.venv\Scripts\python.exe' -X utf8 scripts/check_env.py
```

| 验证 | 实际结果 |
|---|---|
| Phase 2 独立测试 | 44 项通过 |
| Phase 0、1、2 全量回归 | 111 项通过，1 项跳过。原 Phase 0 和 Phase 1 测试未修改 |
| 归档时复跑同一全量回归命令 | 111 项通过、1 项跳过、0 项失败。跳过项仍为缺少 Windows 符号链接创建权限 |
| 默认合成样例 | 20 项复制、1 项判重、11 项留置。核对 S25–S28 分配和实际复制结果 |
| S05、S06、S16 人工操作 | 21 项复制、1 项判重、1 项用户跳过、9 项留置。批准的 S06 进入待确认区 |
| 文件安全 | 原 38 个样例的路径、内容和修改时间一致。成功副本及重复项对应目标的 SHA-256 与源一致。验证已有目标、提交抢占、相同元数据下的源内容改变、源删除、Windows 独占文件句柄及目录联接 |
| 运行、清单和 CLI | 验证取消、重复及并行执行、持久化中断、清单往返与迁移、只读预览和显式确认。编译、环境自检与依赖检查通过 |

### 后续集成验证清单

- [ ] 真实 Windows 符号链接。`test_real_symlinks_are_filtered` 因创建权限错误 1314 跳过。真实目录联接及受控重解析元数据用例已分别通过。
- [ ] 真实课件。用户确认目录与允许使用范围后进行只读扫描，再将获准处理的样例复制到独立输出目录并核对源和清单。当前未执行。
- [ ] 非 Windows 文件提交分支。在隔离样例上实机验证硬链接提交、目标抢占时不覆盖、失败后的状态和暂存文件清理。当前未执行。
- [ ] 运行清单崩溃一致性。在合成输入上用独立进程验证副本发布之后、对应清单原子更新之前的进程中断窗口。此前只用受控写入失败验证了停止后续项、保留副本和 `load_run` 拒绝未完成清单，尚未实测该窗口内的真实进程中断。

副本先由文件系统发布，清单随后更新。这两个动作之间若进程崩溃或写入失败，`materials/` 中可能存在已发布副本，而最后一版 `manifest.json` 仍显示 `running`、对应记录仍为 `planned`。只看清单会漏计副本，只看材料目录会把它误认作已持久化的成功项。后续集成验收要核对实际副本及哈希、最后一次持久化状态、后续文件未被复制，以及 `load_run` 拒绝该未完成清单。保留运行目录供人工复核。

### 归档与并行准备

本阶段独立提交及本节一并归档到现有 Python 学习仓库 `main`。以归档提交作为 Batch 3 三个本地分支的共同基线。冻结的接口及变更提案规则见 [架构](ARCHITECTURE.md#phase-2-公共契约冻结)，三条支线的文件所有权和集成边界见 [路线图](ROADMAP.md#batch-3-文件所有权与测试边界)。本轮只做归档和开发环境准备。

## 2026-11-28 · Phase 1

用户已正式验收 Phase 0。本次从 `7b784ec516c0da3e5c6eda1010f79679d633db97` 开始 Phase 1。开发前 CourseFlow 工作区干净，Phase 0 全量基线为 6 项通过。Phase 1 完成自查后，用户明确确认报告级验收通过，允许在 GitHub 同步核验后进入 Phase 2。

### 实际修改文件

| 文件 | 实现或更新 |
|---|---|
| `courseflow/config.py` | 加载 v1 规则 JSON，验证字段、重复键、版本、路径标签、类型和引用，编译单位正则，生成只读配置及规范化 JSON `rules_json` |
| `courseflow/core/scanner.py` | 逐条生成 `FileRecord` 或 `ScanNotice`。支持递归和单层，预先排除项目、输出、环境和缓存，过滤链接与重解析点并区分入口和子项异常 |
| `courseflow/core/classifier.py` | 分别处理课程、章或周、类型的文件名与最近父目录证据，记录冲突、日期、显式单课程和前缀等判定理由 |
| `main.py` | 新增只读 `scan` 命令，展示文件元数据、分类证据、过滤与错误摘要 |
| `tests/test_phase1.py` | 新增 Phase 1 独立测试，逐条核对 S01–S38，覆盖配置、边界、分类和 CLI |
| `README.md`、`docs/PROJECT_SPEC.md`、`docs/ARCHITECTURE.md`、`samples/README.md`、`docs/PROGRESS.md` | 补齐命令用法、已实现接口、样例验证和验收记录 |

### 实际验证

命令在 CourseFlow 目录用项目 `.venv` 的 Python 3.13.15 执行。

| 命令 | 结果 |
|---|---|
| 开发前 `python -X utf8 -m pytest -q` | 6 项通过，建立 Phase 0 回归基线 |
| `python -X utf8 -m pytest -q -ra tests/test_phase1.py` | 61 项通过，1 项跳过 |
| `python -X utf8 -m pytest -q -ra` | 67 项通过，1 项跳过。含 Phase 0 的 6 项回归 |
| `python -X utf8 -m compileall -q main.py courseflow scripts samples tests` | 通过 |
| `python -X utf8 scripts/check_env.py`、`python -m pip check` | Tk/ttk、依赖与中文 Agg 绘图自检通过，依赖无冲突 |
| `git diff --check`、`git status --short --branch --untracked-files=all`、Markdown 链接和表格检查 | 通过。核对 7 份 Markdown、23 个相对链接和 5 个新 Python 文件。CourseFlow 内只有本节列出的变更，暂存区为空 |

| 验收项 | 实测结果 |
|---|---|
| 逐条核对 S01–S38 | 32 个文件的课程、单位、类型、状态、日期和预期理由均匹配。实际状态为 21 个就绪、11 个待确认。另有 2 个文件被过滤、4 个目录提前剪枝、0 个扫描错误。扫描前后 38 个文件的路径、内容及修改时间一致 |
| 扫描范围与异常 | 单层 22 个文件，`.pdf` 白名单 8 个文件。空源无记录，缺失和非法源入口错误。项目、指定输出、环境及缓存子树未被枚举。权限故障通过受控 `PermissionError` 验证，根目录中止，子项返回诊断 |
| 链接与重解析点 | 真实 Windows 目录联接通过，联接本身及其下级目录作为源入口均被拒绝。符号链接和其他重解析点的过滤分支通过受控元数据验证 |
| 分类及配置拒收 | 章和周模式、中文数字与边界值、日期、纯英文 token、单课程、数字前缀、按维度父上下文及配置拒收均通过。规范化配置可重新加载 |
| CLI | 独立进程通过默认规则、中文输出、单层、排除目录及入口报错用例。扫描未创建指定输出目录 |

### 遗留问题与验收结论

- 当前 Windows 会话创建符号链接返回权限错误 1314，因此真实符号链接用例跳过。该项仍需在可创建符号链接的 Windows 环境补跑。
- 本阶段使用隔离合成目录。真实课件目录与使用范围仍待用户确认，真实资料尚未扫描。
- 本地 Phase 1 自查通过。共享模型、样例规则和人工标注沿用 Phase 0 的版本。
- 归档复跑 `python -X utf8 -m pytest -q -ra` 得到 67 项通过、1 项跳过。Phase 1 使用独立提交归档至现有 Python 学习仓库的 `main` 分支，提交范围为 `CourseFlow/`。
- `git push origin HEAD:refs/heads/main` 成功，`git ls-remote --exit-code origin refs/heads/main` 核对远端为 `488e462c6ab80eb99cec18df291dfc89cc11233d`。暂存区检查确认提交仅包含预期的 10 个 CourseFlow 文件，忽略项和敏感信息检查通过，仓库内其他项目未纳入提交。[归档提交](https://github.com/zzzyw9191/python-learning/commit/488e462c6ab80eb99cec18df291dfc89cc11233d)

### 后续集成验证清单

- [ ] 在有符号链接创建权限的 Windows 环境补跑 `test_real_symlinks_are_filtered`。历史实机测试状态为跳过，真实目录联接测试已单独通过。
- [ ] 用户确认真实课件目录及允许使用范围后，用真实课件完成只读扫描和集成核对。当前未执行。

## 2026-11-28 · Phase 0

本地工作及验证已完成，用户已正式验收通过。以下保留 Phase 0 当时的产出和核验记录。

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
| 记录需求差异和 P0/P1/P2 | 已完成，随 Phase 0 通过用户验收 |
| 定义数据接口和 JSON 规则结构 | 已完成，接口文档与数据类已建立 |
| 独立样例和人工预期可重现 | 已完成，38 个文件实际生成 |
| 建立环境检查与测试框架 | 已完成，依赖、Tk/ttk、中文绘图、编译和六项测试通过 |
| 定义每个阶段的产出、测试和验收，停在 Phase 0 | 已完成，Phase 1 尚未开始 |

Phase 1 已在用户确认后使用隔离样例开展，实际结果见本页 Phase 1 记录。真实目录验证等待用户指出可读路径和可使用范围，评分细则等待原课件或课程通知。
