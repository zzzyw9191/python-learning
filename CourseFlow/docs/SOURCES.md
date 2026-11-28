# CourseFlow 来源记录

## 用户与课程资料

| 来源 | 状态 | 用途 |
|---|---|---|
| 用户本次《CourseFlow v2.0 项目启动指令》 | 已读取 | 当前规范与阶段边界，有明确调整时优先 |
| `%USERPROFILE%\Desktop\小组项目说明书-课程资料整理助手.md` | 本地已读取，v1.0，2026-11-28 | 保留初版功能、分类与安全约束、报告及最终验收，取第 2 节的评分转述 |
| `%USERPROFILE%\Desktop\66a96b76730b43e37f99987a1edd3b24.png` | 已查看用户附图并核对文件存在 | Idea B 选题参考，包含预览、命名整理、章节资料清单及样例演示。图中工具名作为建议参考 |
| `D:\Python_project\1. Python介绍.pptx` 第 12 页 | 指定路径不可访问，已搜索工作区、桌面、文档、下载和本地部分 D 盘常见位置，未找到匹配原件 | 评分权重、评分方法、汇报周次暂只引用说明书转述。仍需用原课件或老师当期通知复核 |
| 当前 Python 学习仓库的 README 与 `course_2026` | 已检查目录、文件清单和环境信息 | 确认现有课堂练习及其环境是不同工程。未发现 CourseFlow 或可直接核验上述评分的课件 |
| `samples/expected.csv` | 本阶段人工编制 | 样例名、测试内容与期望标签为人工构造，可随项目分享 |

## Phase 0 已查阅的技术文档

- 用于区分具体文件系统路径、纯相对路径以及 Windows 语义。[Python pathlib](https://docs.python.org/3.13/library/pathlib.html)
- 用于核对 Windows 重命名遇到已存在目标时的行为，落实与边界测试安排在 Phase 2。[Python os.rename](https://docs.python.org/3.13/library/os.html#os.rename)
- 用于查阅 Tcl/Tk 环境检查以及 Tkinter 线程模型。[Python tkinter](https://docs.python.org/3.13/library/tkinter.html#threading-model)

NumPy、Matplotlib、pytest 的实际版本与安装验证见 [PROGRESS.md](PROGRESS.md)。本阶段未复制外部项目代码、规则或界面。将来若使用说明书提到的 organize-tool 等项目，须记录可定位来源、版本、许可证、借鉴内容和本组修改。
