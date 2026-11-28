# CourseFlow 开发路线与验收

每次只开展用户已授权的阶段或并行任务，按原 Phase 编号分别验收。阶段自查后在 [PROGRESS.md](PROGRESS.md) 记录实际命令、结果、未决项和验收状态。依赖阶段和下一批需要用户确认后才能启动。P2 不进入以下必交验收。

## 六批开发顺序

| 批次 | 阶段 | 启动依赖与结束关卡 |
|---|---|---|
| Batch 1 | Phase 0 | 核对需求、建立工程、冻结公共契约和首次同步 GitHub。以本地验证、远端提交核验及 Phase 0 用户验收收口 |
| Batch 2 | Phase 1 → Phase 2 | Phase 0 验收后开始 Phase 1。Phase 1 单独验收后才能启动 Phase 2。合并前跑扫描、分类、规划、复制和清单回归 |
| Batch 3 | Phase 3、Phase 4、Phase 5A 并行 | Batch 2 验收后，各任务从同一基线开始。分别通过报告、资料库和 GUI 框架测试。合并后使用同一份清单验证报告和资料库，检查框架页签，并冻结页面接口 |
| Batch 4 | Phase 5B、Phase 5C、Phase 5D 并行 | Batch 3 关卡通过后，各页从同一基线启动，使用独立的假服务和临时文件。合并后在框架中同时加载三页，跑页面测试与核心回归 |
| Batch 5 | Phase 5E → Phase 6 | Batch 4 验收后集成真服务，先通过 Phase 5 整体验收，再启动独立测试与对照实验。合并前重跑完整回归和端到端流程 |
| Batch 6 | Phase 7 | Phase 6 验收后打包、复现和答辩彩排，以交付物核对及用户验收收口 |

## 各阶段的接口、文件范围与验收

下表的路径相对 `CourseFlow/`。任务的测试各自放入指定文件，新增多个同类用例时放在同名测试目录。共享样例和接口由批次关卡统一评审。

| 阶段与直接依赖 | 输入与可检查产出 | 文件范围 | 测试与验收 |
|---|---|---|---|
| Phase 0 · 用户启动 | 原说明书、附图、v2.0、环境与本地仓库 → 骨架、规格、接口、配置、样例、进度、GitHub 同步 | 骨架、`docs/`、`courseflow/core/models.py`、`config/rules.json`、`samples/`、`scripts/check_env.py`、`tests/test_phase0.py` | 38 条样例重建、六项基础测试、依赖和 Tk/中文绘图自检，确认仅提交 CourseFlow，远端提交与本地一致。用户验收后开始 Phase 1 |
| Phase 1 · Phase 0 | 规则 JSON、目录和扫描选项 → 校验后的配置、扫描记录与诊断、分类及证据 | `courseflow/config.py`、`courseflow/core/scanner.py`、`courseflow/core/classifier.py`、`main.py` 的扫描入口、`tests/test_phase1.py` | 独立目录逐条比对 S01–S38。覆盖空目录、缺失或不可读、单层、项目/缓存/输出排除、链接和联接。检查章/周、日期、中文数字、单课程和配置拒收 |
| Phase 2 · Phase 1 | 扫描快照、分类、人工决策、输出根 → 预览计划、复制、日志、`RunResult` 与清单读写、`plan`/`apply` CLI | `courseflow/core/planner.py`、`courseflow/core/executor.py`、`courseflow/core/manifest.py`、`main.py` 的计划与执行入口、`tests/test_phase2.py`、`tests/fixtures/manifest_v1.json` | 比对 S25–S28 重名及 S05/S06/S16 人工动作。检查非法路径、源变动、目标抢占、失败、取消和重复运行。源内容不变，终态与哈希一致，清单可往返 |
| Phase 3 · Phase 2 | 手工构造及真实样例运行的 `RunResult` → `Statistics`、CSV、Markdown、分布图与覆盖热力图 | `courseflow/reporting/`、`tests/test_phase3.py` | 覆盖部分失败、空输入、全待确认、无矩阵分母、S37 CSV 安全文本，图与成功项一致，中文及迁移后相对链接可查 |
| Phase 4 · Phase 2 | 版本化清单、临时目录、`SearchQuery` → `LibraryEntry`、组合查询和打开路径检查 | `courseflow/library.py`、`tests/test_phase4.py`，模块自有 CLI 验证入口 | 使用固定清单和临时材料测试大小写、零结果、组合、失败/重复/待确认、缺失、越界和目录迁移。只定位本次成功输出 |
| Phase 5A · Phase 2 | 公共数据契约、三个页面名称 → Tk 框架、页面容器、事件与后台任务转发约定 | `courseflow/gui/__init__.py`、`courseflow/gui/shell.py`、`tests/test_phase5a.py` | 以三张占位页和假任务验证页面切换、进度、错误、取消和线程边界。框架可独立测试 |
| Phase 5B · Phase 2/5A，Batch 3 通过 | 样例 `Plan`、`Classification`、假预览/执行回调 → 整理预览页 | `courseflow/gui/preview_page.py`、`tests/test_phase5b.py` | 用假回调检查路径/规则输入、分类理由、修正/跳过、参数变化使旧计划失效、执行确认、重复点击、进度和取消 |
| Phase 5C · Phase 3/5A，Batch 3 通过 | 合成 `Statistics`、报告路径和临时图片 → 统计报告页 | `courseflow/gui/report_page.py`、`tests/test_phase5c.py` | 以固定统计检查成功/失败摘要、分布图、覆盖矩阵及空结果，模拟报告缺失与打开错误 |
| Phase 5D · Phase 4/5A，Batch 3 通过 | 合成 `LibraryEntry`、`SearchQuery` 和假查询/打开服务 → 资料库页 | `courseflow/gui/library_page.py`、`tests/test_phase5d.py` | 检查搜索条件组合、运行切换、零结果、选择和打开错误。用临时目录验证打开请求传入正确目标 |
| Phase 5E · Phase 5B/5C/5D | 三页、框架、核心与报告/检索服务 → `app.py` 真实装配与 Phase 5 整体验收 | `app.py`、`courseflow/gui/controller.py`、`tests/test_phase5e.py`，确需修改其他模块时单列说明 | 实机验证选择目录到打开资料的完整流程，报告和库对应同一次运行。取消、计划失效、重复点击、错误与 GUI/CLI 结果对齐，扫描/复制时窗口仍可交互 |
| Phase 6 · Phase 5 整体验收 | 已集成应用与独立标注数据 → 完整回归、三方法对照、耗时及异机复现记录 | `tests/test_phase6.py`、`tests/fixtures/independent/`、`experiments/`、`docs/` 中的实验报告 | 独立数据未参与规则调试，同输入、配置固定、结果可重复。报告准确性、冲突处理及耗时实测，记录另一台 Windows 电脑复现和差异 |
| Phase 7 · Phase 6 | 已验收版本、课程通知与实测证据 → 源码和说明、演示数据、成品报告、PPT、录屏和贡献清单 | `README.md`、`docs/`、独立交付包。只将获准公开的材料纳入仓库 | 另一组员按 README 独立复现，至少两次计时彩排，核实课程提交要求、数量、截图和分工 |

## 并行分支与合并关卡

1. 并行批次获准后，从同一个已验收基线为每个任务建独立分支和 worktree。各用自己的测试临时目录和生成输出。主工作区继续用于协调与最终验收。
2. 并行任务按表中范围修改。公共模型、规则格式、运行清单和页面接口由集成人统一维护。确需变更时先列出受影响的生产者和消费者、修订契约和共享样例，经确认后更新基线并复测，避免多个任务同时改同一公共文件。各支线的验收证据先交集成人，由集成人统一更新 `PROGRESS.md`。
3. 批内各任务先独立运行自己的测试并检查实际 diff。完成后在独立集成分支按批次关卡合并，运行全量 pytest、相关阶段回归和批次集成用例。发现冲突或回归时保留各分支，查明影响并重新验收。
4. 汇总时分别记录原 Phase 编号、Phase 5 子编号、命令、结果和用户验收状态。只在相应关卡通过并获用户确认后合入主线或开始依赖阶段，保留各阶段记录。

### Batch 3 文件所有权与测试边界

三条支线均从 Phase 2 验收归档提交开始。路径相对 `CourseFlow/`。独立测试在各自 worktree 运行，使用 `tmp_path` 或同等隔离的临时目录，交给集成人的证据需注明所在提交。

| 本地分支 | 独占修改范围 | 接口与独立测试 |
|---|---|---|
| `courseflow/phase3-reporting` | `courseflow/reporting/`、`tests/test_phase3.py` 或同名测试目录 | `summarize(RunResult) -> Statistics`、`build_report(RunResult, Statistics) -> list[Path]`。用合成 `RunResult` 和隔离运行检查 CSV、Markdown、图表、空数据、失败、待确认、覆盖分母和相对链接。只写报告产物 |
| `courseflow/phase4-library` | `courseflow/library.py`、`tests/test_phase4.py` 或同名测试目录。验证入口在资料库模块内 | `load_library(run_dir)`、`search(entries, query)`、`resolve_open_path(run_dir, entry)`。只读复用 `load_run` 与现有 v1 夹具，在临时目录检查成功项、组合筛选、缺失、迁移和路径边界 |
| `courseflow/phase5a-gui-shell` | `courseflow/gui/__init__.py`、`courseflow/gui/shell.py`、`tests/test_phase5a.py` 或同名测试目录 | 三个占位页面与假后台任务，检查页签、进度、错误、取消和 Tk 主线程边界。页面挂载和任务回调接口在 Batch 3 合并关卡评审冻结 |

共享模型、阶段 0–2 核心模块与测试、`main.py`、规则、`tests/fixtures/manifest_v1.json` 和共享文档由集成人维护。支线发现共享契约问题时先提交变更提案。冻结的文件、测试断言和夹具按基线复用。合并关卡使用同一份 v1 清单交叉验证报告与资料库，并独立检查 GUI 框架。运行清单崩溃一致性及其他遗留验证按进度清单留证。[公共契约](ARCHITECTURE.md#phase-2-公共契约冻结) · [集成验证清单](PROGRESS.md#后续集成验证清单)

## 规则对照实验设计

Phase 6 使用独立构造或明确获准使用的一份盲标样例。预先固定文件清单、课程 ID、单位、类型和待确认状态，区分歧义、未知、干净命名及必须依赖父目录的子集。与开发样例分开，组员复核存在争议的标签后再冻结。记录独立数据和规则版本，保留到逐文件结果，不上传私人材料。

| 方法 | 允许的识别证据 |
|---|---|
| A · 后缀 | 使用相同后缀映射与其他资料兜底，课程和章节留空，缺课程时待确认 |
| B · 文件名 | 在 A 上加入文件名别名、正则、类型关键词和同层冲突判定 |
| C · 完整规则 | 在 B 上加入最近父目录的分维度补全和冲突判定。基准使用多课程、关闭数字前缀。另用已声明的单课程样例验证可选项 |

同一扫描集合、硬件和配置映射下，逐字段报告与人工标注一致的分子/分母，空值仅在人工同样留空时算该字段一致。另报告整条一致率、非空识别数与其中正确数、应待确认项留置数，以及被错误判为就绪的冲突数。分别记录扫描、分类、哈希、复制、报告耗时与样本量、字节数、存储介质，固定同一设置重复五次取中位数。无有效分母写“不可计算”，无实验结果写“未运行”。
