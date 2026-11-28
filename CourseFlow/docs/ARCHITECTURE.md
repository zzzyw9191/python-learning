# CourseFlow v2.0 架构与接口

本文记录共享契约及各阶段接口。共享类型见 [models.py](../courseflow/core/models.py)。Phase 1 已实现规则加载、扫描、分类和对应命令，阶段验收状态见 [项目进度](PROGRESS.md)。

## 模块与数据流

```text
main.py (CLI) / app.py (Tkinter)
  -> config.load_rules
  -> core.scanner -> core.classifier -> core.planner -> core.executor
                                                          |
                                                          v
                        reporting.statistics / reporting.builder
                                                          |
                                               manifest.json -> library
```

CLI 和 GUI 都只协调工作流。分类、规划及执行不依赖 Tkinter 或 Matplotlib。绘图通过报告模块使用离屏后端。GUI 工作线程执行扫描、哈希和复制，主线程通过队列和 `after()` 更新控件。参数、规则、修正或跳过决策一旦变化，旧计划失效。执行期间禁用重复启动，取消只在两项之间生效。

| 阶段与模块 | 接口 | 主要约定 |
|---|---|---|
| Phase 1 · `config` | `load_rules(path: Path) -> RulesConfig` | 校验版本、键、值、正则和引用，提供规范化后的 JSON 快照，错误附字段定位 |
| Phase 1 · `core.scanner` | `scan(root: Path, options: ScanOptions) -> Iterator[FileRecord \| ScanNotice]` | 生成器逐条产出文件或诊断。调用方收集成 `ScanSnapshot` 用于预览。根不存在或不可访问时报入口错误，子项异常产出诊断并尽可能继续 |
| Phase 1 · `core.classifier` | `classify(record: FileRecord, rules: RulesConfig) -> Classification` | 只用文件名/相对父目录和后缀，不读内容。每个维度的证据有代码、来源和文字说明，可记录明确命中的规则和候选 |
| Phase 2 · `core.planner` | `build_plan(scan: ScanSnapshot, classifications: Iterable[Classification], decisions: Iterable[ReviewDecision], output_root: Path, rules: RulesConfig) -> Plan` | 以源相对路径一对一关联，拒绝缺项、重复或串项。保留自动结果、人工决策及有效结果，按稳定顺序排冲突，预览可读哈希 |
| Phase 2 · `core.planner` | `validate_plan(plan: Plan) -> tuple[PlanIssue, ...]` | 验证结构、路径边界、规则与动作一致性，返回空元组表示结构校验通过。CLI 导入的计划 JSON 在执行前按同级契约校验 |
| Phase 2 · `core.executor` | `execute(plan: Plan, on_progress: Callable[[ExecutionRecord], None] \| None = None, should_cancel: Callable[[], bool] \| None = None) -> RunResult` | 执行前结构复查，每项检查最新源和目标、复制、持久化终态。进度回调收已记录的结果 |
| Phase 2 · `core.manifest` | `load_run(run_dir: Path) -> RunResult` | 检查清单版本和终态记录，由传入目录确定 `run_dir`。清单仍在运行或中断时返回可读错误 |
| Phase 3 · `reporting.statistics` | `summarize(result: RunResult) -> Statistics` | 从执行状态及计划规则快照统计，正式覆盖按用户声明的章次与类型 |
| Phase 3 · `reporting.builder` | `build_report(result: RunResult, statistics: Statistics) -> list[Path]` | 输出清单、报告与统计图到本次运行目录，返回实际生成的文件路径 |
| Phase 4 · `library` | `load_library(run_dir: Path) -> tuple[LibraryEntry, ...]`，`search(entries: Iterable[LibraryEntry], query: SearchQuery) -> tuple[LibraryEntry, ...]` | 从可信运行目录的版本化清单取成功项。查询条件组合用 AND，关键词按原文件名、目标文件名不区分英文大小写匹配 |
| Phase 4 · `library` | `resolve_open_path(run_dir: Path, entry: LibraryEntry) -> Path` | 重新验证运行身份、目标相对路径、存在性与文件边界，由入口调用系统查看方式 |

业务模块使用标准库与简单数据类。报告用字典计数、NumPy 构造覆盖矩阵或汇总大小数值、Matplotlib 出图。测试使用 pytest。Windows 优先，其他平台的应用文件打开行为及不覆盖提交语义另行验证。

## Phase 1 实现

- `load_rules` 从 UTF-8 JSON 构造 `RulesConfig`。规则映射和数组用只读对象保存，单位正则在加载时编译。`rules_json` 提供完整的规范化 JSON，后缀统一为小写。`scan_options` 将规则和调用方提供的项目根、排除路径及单层选项转换为既有 `ScanOptions`。字段错误返回带路径的 `RulesError`。
- `scan` 逐条返回 `FileRecord` 或 `ScanNotice`。源目录入口失败时抛出 `ScanError`，无法读取的子目录或条目以诊断返回。项目、指定输出、当前虚拟环境与已知环境或缓存名称在下钻前排除。Windows 校验目录路径各组件的原始文件属性，枚举子项时使用不跟随链接的元数据判断重解析点。[Windows 文件属性](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getfileattributesw) · [Python 目录条目](https://docs.python.org/3.13/library/os.html#os.DirEntry.stat)
- `classify` 使用源相对路径，按课程、章或周、类型分别查找最近有证据的父目录。每个有效候选记录命中的别名、关键词或编号。数字前缀只在选定单位模式缺少显式证据时启用。日期从文件名的 `YYYY-MM-DD` 识别，重复的同一日期合并，多个不同有效日期留空并给出理由，非法日期也会生成诊断。
- `main.py scan` 输出文件元数据、分类证据及过滤和错误计数。普通过滤及待确认项不影响退出状态。规则错误、源目录入口错误或任何扫描错误使退出码为 1。

## 字段、存储和计数口径

- `FileRecord.source_path` 是验证后的绝对路径。源相对路径是整条数据流的键，内存用 `PurePosixPath`，JSON 使用正斜杠，读回后再按本机路径规则校验。后缀含点、转小写，`size_bytes` 单位为字节，`mtime_ns` 为纳秒。
- `Classification` 使用稳定课程 ID、整数单位和类型字符串，无法判定的值为 `None`。输出用配置的课程展示名及 `第03章` / `第03周`。待确认状态由冲突或缺课程等证据确定。展示用显式日期采用 ISO 格式。
- `PlanItem.target_relative_path` 相对 `materials/`。留置和用户跳过没有目标。批准待确认项仍保留待确认分类状态，但规划复制到待确认区。同名同内容项共用目标，其 `duplicate_of` 记录首个复制项的源相对路径。执行记录的哈希和错误字段按实际情况填写。
- `Plan.rules_json` 固化整个已校验规则。预览 JSON 和执行清单的传输格式见下节。读入未知版本、破损 JSON 或非法字段时给出可读错误。
- `Statistics.counts` 键为 `scanned_files`、`filtered_files`、`pruned_dirs`、`filtered_unknown`、`scan_errors`、`needs_review`、`skipped_user`、`skipped_duplicate`、`copied`、`failed`、`held_review`、`cancelled`。剪枝只计目录本身，文件未被枚举的数量无从计入。`scanned_files` 为形成 `FileRecord` 的文件数，六种执行终态的合计等于该值。`needs_review` 为原自动待确认数，可与执行终态重叠。
- 两张分布图只计实际复制成功项，无法判定的维度用“待确认”分桶。覆盖矩阵只统计正式分类的成功项，只为配置声明的组合生成零或正计数，覆盖率分母是声明组合数。无声明时省略百分比，提示缺少预期配置。报告措辞用“当前结果未检测到”。CSV 用 UTF-8 BOM，表格公式前缀的文本需要防注入转义，JSON 保留原始字符，Markdown 图用相对链接。
- 资料库基于所选一次运行的清单读取成功项，按相对目标定位，整个运行目录迁移后仍能使用。打开前对越界、链接、丢失文件给出反馈。普通文档可调用系统查看器，可执行文件、快捷方式和脚本只提供定位或使用明确的文本查看方式。

## Phase 0 公共契约

以下约定与 [models.py](../courseflow/core/models.py)、[rules.json](../config/rules.json) 已通过 Phase 0 验收。Phase 1、2 按此契约实现并验证读写，Batch 3 在同一契约上分支。

| 契约 | 固定格式、写入方与读取方 |
|---|---|
| 数据模型 | `models.py` 定义扫描、证据、人工决策、计划、执行、统计和检索类型。调用按源相对路径关联，枚举字面值和字段空值含义按本文约定 |
| 预览 JSON v1 | 顶层为 `schema_version`、`plan_id`、`source_root`、`output_root`、`rules`、`scan_notices`、`items`。由 Phase 2 规划模块读写，`items` 与 `PlanItem` 一一对应 |
| 运行清单 `manifest.json` v1 | 顶层为 `schema_version`、`run_id`、`status`、`plan_id`、`source_root`、`output_root`、`rules`、`scan_notices`、`records`。Phase 2 的执行/清单模块唯一写入。Phase 4 通过 `load_run` 读取，Phase 3 统计使用同一次 `RunResult` |
| 清单记录 | `records` 与 `ExecutionRecord` 一一对应，键为 `item`、`status`、`finished_at`、`target_sha256`、`error_code`、`error_message`。顶层可在执行中使用 `running`，未执行项为 `planned` 且完成时间为空。写出终态时所有记录使用数据模型列出的六种终态 |
| 可读清单 `inventory.csv` | Phase 3 输出 UTF-8 BOM，按计划稳定顺序一源文件一行。列固定为 `source_relative_path`、`target_relative_path`、`course_id`、`course`、`unit_number`、`unit`、`material_type`、`size_bytes`、`suffix`、`classification_status`、`execution_status`、`reasons`、`date`、`error_code`、`error_message`。空值输出为空单元格。分类字段取有效分类，理由为可读文字。资料库独立从 JSON 操作清单获取可追溯记录 |
| 规则 JSON v1 | 本文下节定义字段、类型及引用，Phase 1 校验；每次运行通过 `rules` 存一份完整快照。后续页面、统计和检索共同使用该版本 |

预览和清单采用 UTF-8。对象和数组按数据类字段与顺序存储，路径按约定序列化，规则快照 `rules` 是 JSON 对象，日期为 ISO 8601，时间为带 UTC 偏移的 ISO 8601，空值为 `null`。运行目录按实际加载位置解析，绝对源路径与输出根仅保留溯源信息。公共接口变更先统一更新契约、共享样例和受影响测试，再由各分支使用一致基线。

## 并行开发与集成边界

| 阶段 | 可独立使用的输入与替身 | 模块边界 |
|---|---|---|
| Phase 3 | 用手工构造的 `RunResult`，覆盖成功、失败、取消及留置。文件输出指向 `tmp_path` | 报告从执行结果计算，生成 CSV、Markdown 和图片。运行清单由执行模块管理 |
| Phase 4 | 用 Phase 2 提供的 v1 合成清单及 `tmp_path` 中的目标文件，另构造缺失、非法路径和未知版本用例 | 只读加载和筛选资料，文件打开前验证路径。从清单获取信息，无需运行报告或业务页面 |
| Phase 5A | 用占位页以及假的工作线程/消息验证页签和界面生命周期 | 提供承载三页的 Tk 容器、后台任务状态和主线程事件转发。在 Batch 3 关卡确定页面挂载、回调与状态显示接口 |
| Phase 5B | 用构造好的 `Plan` 和 `ExecutionRecord`，替换预览、执行及取消回调 | 整理页采集流程参数及人工决策，展示证据和计划。通过传入回调请求服务 |
| Phase 5C | 用固定 `Statistics` 和临时 PNG/Markdown，替换打开报告回调 | 报告页展示已计算的统计和生成路径，由调用方提供数据 |
| Phase 5D | 用 `LibraryEntry`、`SearchQuery` 和假的装载、查询、打开回调 | 资料库页采集查找条件、展示和选中结果，通过回调请求服务 |
| Phase 5E | 显式装配三页和真实服务，以新建临时源/输出完成往返 | 控制器安排任务并向页面传状态。一次执行产出的同一 `RunResult` 和运行目录用于统计和资料库。GUI 与 CLI 均调用已验收的核心 |

三页代码各自写入独立模块，通过框架提供的容器挂载。页面间的数据变化由 Phase 5E 的控制器转发。Tk 控件的更新在主线程，跨线程只传数据和状态。Git 分支、worktree、文件范围及合并关卡见 [ROADMAP.md](ROADMAP.md)。

## 规则 JSON 设计

样例见 [rules.json](../config/rules.json)，采用 UTF-8。Phase 1 校验器拒绝未知版本、未知键、重复 JSON 键、类型不符、悬空 ID、无效正则或文件系统非法标签。错误定位到字段。包含类型集合约束、ID 唯一性、大小写等价重复、布尔值与整数类型区别。配置空列表及空字典按字段语义处理。

| 字段 | 格式与约束 |
|---|---|
| `schema_version` | 整数，现为 1 |
| `scan.recursive` | 布尔值，默认递归。普通子目录在单层模式下不下钻 |
| `scan.excluded_dir_names` / `ignored_name_prefixes` / `ignored_suffixes` | 各为字符串列表，分别按整层目录名、文件名前缀、带点后缀过滤，比较忽略英文大小写 |
| `scan.allowed_suffixes` | `null` 表示不限制，非空后缀列表为白名单。禁止把项目和选定输出目录的实际路径仅交给名称配置 |
| `classification.mode` / `default_course_id` | `multi_course` 配 `null`，`single_course` 配现有 ID，仅无课程证据时生效 |
| `classification.use_parent_context` / `chapter_mode` / `allow_numeric_prefix` | 布尔值、`chapter\|week`、布尔值。按当前单位模式解释编号 |
| `classification.unit_patterns` | `chapter` 和 `week` 各有非空正则列表，每个模式须能编译且有命名组 `unit`。收集命中去重后校验编号 1–99 |
| `classification.courses` | 非空映射，键为小写 ASCII ID（字母起始，可含数字、下划线）。每项为非空 `label` 及 `aliases` 列表。展示名也参与识别。跨课程别名重叠允许并由分类标记冲突 |
| `classification.type_keywords` / `extension_fallback` | 类型名映射到关键词列表，后缀映射到已有类型。`其他资料` 为系统兜底，`待确认` 等系统标签保留 |
| `coverage` | 可为空映射。按已有课程 ID 声明不重复的 `units` 与已有 `material_types`，两组均须非空。编号使用当前章/周模式 |

固定边界排除在扫描器通过规范化实路径检查。源根位于项目自身时拒绝，源包含项目时只剪枝项目子树。排除已知输出根、虚拟环境和缓存目录。发现自定义项目虚拟环境时由入口加入运行时排除路径。链接和重解析点在解析及下钻前检查。

## 规划、执行和恢复

1. 源和输出根解析为绝对路径，禁止相同或输出位于源内。拒绝路径穿越、绝对目标、保留设备名、尾部点/空格、路径分隔符、空段、控制字符、符号链接及重解析点等危险情况。用路径组件检查归属，不用字符串前缀。执行前对实际父路径和边界再检查。
2. 计划按源相对路径的 `(casefold, 原值)` 排序，按 Windows 不区分大小写分配目标。原名碰撞以相同自然目标路径为一组。与组内已分配项的 SHA-256 和大小相同则复用该项的目标，否则从 `__2` 找可用名，避开已分配的目标和待分配的自然文件名。同内容不同自然名分别保留。保存准备复制和重复候选的源哈希，复制时复核。预览阶段不创建分类目录。
3. 执行需经确认，新建独立 `run_时间戳_短ID/materials`。先持久化计划及待执行状态。逐项复查源尺寸、修改时间、哈希、路径，以及目标空闲。用 `shutil` 复制到同目标目录下的唯一临时文件，校验源/临时文件哈希及源元数据后提交。Windows 同目录提交拟用 `Path.rename` 的目标已存在即失败行为，目标被占用时保留预览名称并要求重做预览。[Python os.rename](https://docs.python.org/3.13/library/os.html#os.rename)
4. 运行清单可通过临时 JSON 文件替换更新，逐条持久化。单项失败后继续，最终状态为部分失败。重复项只在其计划引用的目标已成功并经校验后标为重复跳过。取消时已完成项保留，其余按已确定的跳过、留置或取消终态记账。清单无法写入时暂停后续文件，报告已输出文件与最后持久化状态可能不一致。
5. 中断后保留运行目录供复核，重复运行生成新目录。将输出已提交但清单尚未更新作为可诊断的中断窗口。默认不自动恢复、覆盖或清理已有运行目录。
