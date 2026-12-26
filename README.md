# 编程 + Agent 开发学习平台（0.6.5）

面向中文零基础用户的 **Python · SQL · R · Agent 开发** 交互式学习系统，当前版本 v0.6.5。提供桌面 app 与网页双模式，覆盖讲解、练习、AI 点评、错题本、成就、热力图和学习报告。

## 第一批试学

首页点「进入试学」，选择「AI 产品开发与质量验收」的任一单元。18 道新题包含 8 道 API 与 JSON、5 道重复提交验收和 5 道心理学评分量规。18 道原题仅供补基础。新题在本机判定，主观解释需要自行核对（支持看答案前把握度校准、原句证据摘录与三态量规核对）。A08、B05 和 E09 当日可预演，本单元前置题各首次通过满 48 小时后开放不同材料的正式复测。

C++ 课件与运行器已从本机移除，[GitHub 历史归档](https://github.com/xemberis/learning-system/tree/archive-cpp-20261221/content/cpp)保留在原提交。旧成绩不删除。测试请使用独立临时进度库，设置 `LS_TEST_MODE=1`、`LS_PROGRESS_DB` 和 `LS_AI_OFFLINE=1`。

## 技术架构

- **现代桌面与网页工作台（Track B 默认）**：FastAPI（`api/app.py`）+ React / TypeScript / Vite + 自托管离线 Monaco Editor + 可拖拽分栏（`frontend/`），保留 Streamlit 入口（`app.py`，`LS_UI_MODE=streamlit` 可切回）
- PyWebView 桌面套壳（`launcher.pyw`）
- 本地文件存储学习进度、错题、事件与数据导出
- 沙箱运行器执行 Python / SQL / R 练习
- DeepSeek 兼容的 OpenAI API 用于 AI 讲解、点评与开放题评分
- `scripts/` 提供健康检查、备份、审计、性能基线与冒烟测试工具

学习数据默认保存在本机数据目录；数据库、环境文件、日志（`data/launcher.log`、`data/api.log`、`data/streamlit.log`）和虚拟环境均被 Git 忽略，不会上传到 GitHub。`logs/` 空目录已清理并加入 `.gitignore`。

## 环境要求

- Python 3.10+
- pip
- 可选：PyWebView 桌面运行所需的 WebView2（Windows 10/11 自带）

安装依赖：

```powershell
pip install -r requirements.txt
python scripts/health_check.py
```

## 启动

> 安全说明：服务默认仅监听 127.0.0.1（回环），不暴露局域网。

### 方式 A — 桌面 app（推荐日常使用）

```powershell
python scripts/health_check.py                 # 首次检查环境
powershell -ExecutionPolicy Bypass -File scripts/create_shortcut.ps1
```

然后双击桌面「编程学习平台」快捷方式即可；独立窗口、自定义图标、紫色启动画面、关窗口干净退出。入口链（l923-22 按磁盘实况补登，与 `scripts/create_shortcut.ps1:5/:7`、`launcher.pyw:108-122`、`start.bat:19-27` 逐字相符）：`scripts/create_shortcut.ps1` → 生成的快捷方式指向仓库根 `launcher.pyw`（解释器优先 `.venv\Scripts\pythonw.exe`，图标 `assets\app.ico`）→ `launcher.pyw` 自己 spawn `streamlit run app.py` 并开 PyWebView 窗口。`start.bat` 是**另一条独立入口**（建 venv → `scripts/find_port.py` 探空闲端口 → 直接起 streamlit），不被 `launcher.pyw` 调用，只在缺 pywebview 的报错提示里被点名（`launcher.pyw:265`）。

### 方式 B — 开发模式（改代码热重载）

```powershell
streamlit run app.py --server.port 8511
```

浏览器自动打开 http://localhost:8511（与心理系统 8501 错开）。

### 暂时不使用 AI

侧栏的「学习诊断」提供 6 道离线题。提交后先看错题解析，点「去学」直接打开相关讲义和练习，再点「返回诊断解析」继续回顾。最近一次选择会随本机学习记录一起导出。公开部署时，诊断结果仅保存在当前会话。

侧栏打开「暂停 AI 服务」后，本会话的代码题继续在本机运行并记录进度。提问、变式和开放题评分会关闭。当前题的草稿可在本机保存，刷新页面后可以手动恢复。

从首页「找题与草稿」或侧栏「查找练习」按专题、题名、题号、标签和题面跨课程检索。用空格组合关键词，选择课程和学习状态，或打开「只看无需 AI 评分的题目」。筛选「本机草稿」可从保存时间最近的题开始，打开原题后预览、替换或撤销。已下架的题仍能查看保留的草稿。返回找题结果会保留搜索词和页码。

判题完成但写入失败时，可在原题重试保存。若已切换到其他页面，展开顶部「待保存判定」，核对原提交后点「补存这次判定」。补存不会重新执行代码或请求 AI。待保存判定只在当前会话中保留，请在刷新或退出前补存。

在练习页打开「本题提交历史」，按是否通过筛选，查看点评，或对比编辑区和之前的版本。替换后可在继续编辑前撤销一次。查看、替换和撤销都不会执行提交，也不会改动手动保存的草稿。错题本可以按课程筛选，用空格组合题名、专题和题号中的关键词。

在错题本打开「仅显示当前可重做的题目」可隐藏已下架题目，关闭 AI 时还会隐藏需要模型评分的开放题。用「弱项专练」从这个专题最近做错的题开始，答对后只接着练同一专题。也可以从搜索结果重做，后续错题沿用课程与关键词，返回后保留筛选和页码。若旧记录占了多页，用「从最早到期的可练题开始」直接跳到可做的复习题。

首页、学习面板和报告的课程进度只统计现有题目。历史记录仍可导出，累计提交包括旧题，原有徽章保留。

想找某一天练过的题，可从首页「看面板」进入「学习热力图」，在「按日期回看提交」选择近 13 周有记录的日期，再按是否通过筛选。展开能看当时的代码和反馈，点击「回到这道题」可继续练习。即使课程已移除，也能在面板查看原提交。

若希望每次打开页面都不启用模型，在启动服务的 PowerShell 窗口设置 `$env:LS_AI_OFFLINE = '1'`。撤销时在新窗口正常启动即可。该开关只管理应用自身的 AI 请求，不改变代码运行器的网络权限。详见[练习、草稿和 SQL 判题说明](docs/optimization-20261212.md)。

> **AI 判题链路前提（l1007-14；l1114 更新）**：AI 点评依赖 `openai` 包。`.venv` 已于 l1114 批补装 openai 2.44.0（与根解释器同版，已入 `requirements-lock.txt`），`.venv` 起服务即可用 AI 判题，无需再借根解释器。子进程脚本路径由环境变量 `LLM_SCRIPT` 控制（`start.bat` 已显式设置，默认 `D:/code/scripts/llm_call.py`，见 `core/config.py`）。自检：`.venv\Scripts\python.exe -c "import openai"`。

## 学习闭环

- 4 门课程分别记录进度，403 题、78 知识点、7 条学习路径（三项计数会随题库与 `content/paths/` 扩充变动，逐数字的复跑命令与对账见 `docs/insights/learn-readme-numbers-20260922.md`；补题需同批同步的等值点清单见 `plan.md`「题库内容规范」）。
- 每题：讲解 + 编辑器 + 沙箱运行 + AI 老师点评（难度分层）+ 多轮追问 + 错题本。
- AI 出变式题、自适应间隔复习、学习面板、报告导出、AI 进展自查。
- 开放题按 rubric 逐维度评分并追踪历史。
- 多路径交叉推荐：完成一条路径里程碑后，自动推荐其他路径的互补内容。
- 学习数据可导出、可迁移、可备份；关键行为写入学习事件账本。

### 换机器时合并学习记录

进入「学习面板 → 学习数据」，先下载本机备份，再选择以前导出的 JSON 文件。核对作答、复习、评分和事件条数后点击「确认导入」。同一进度库会记住成功导入的数据，刷新页面或换浏览器后也不会重复追加相同内容。新版导出的作答、评分和事件各带独立随机标识。导入多份重叠快照时只补缺少的记录，同一毫秒的两次作答也会分别保留。若同一标识对应不同内容，本次导入会整体撤销。旧版文件缺少标识，只能识别整份数据重复，请优先选一份最新且完整的文件。

旧档若没有作答编号，只有在同一引用的事件提供了可唯一核对的代码哈希、且未发现缺行时，系统才会关联评分。无法确认的评分和事件会独立保留，请对照原始文件手动核对。

首次打开已有进度库时，程序会在独立的 `transfer_ids` 表中为原有历史分配标识，并用触发器跟踪新增和删除。原有记录、评分及表结构保持不变。回退到旧程序时请保留该表和触发器，旧程序仍可使用原有读写方式。旧程序重新导出的文件不含这些标识。

提交编号会按目标库重新分配。旧版文件缺少原编号时，系统按导出顺序、题号和可用的作答信息尝试匹配。无法确认的评分和事件会保留并提示。编辑器草稿和已导入文件的摘要只在本机保存。

锁定版本 Streamlit 在点击导出时按最新的已提交记录生成 JSON，较旧版本仍用页面缓存。公开部署模式关闭进度导入、导出和按日回看入口。

## 信任模型（沙箱边界）

（本节即首页提示所称的「安全边界」章节。）

代码执行器（`core/runners/`）是**护栏而非安全边界**。按部署形态分两档：

- **本机单人（默认，`RUNNER_SECURITY_MODE` 未设或 `local_only`，见 `core/config.py`）**：执行器假设操作者＝机器所有者，隔离目标是「防学生代码的意外事故」（死循环拖机、超大输出、误写文件），不是防恶意用户。现有护栏：子进程隔离＋墙钟超时＋输出/输入字节上限＋工作目录临时化＋env 白名单与 PATH 收窄（见 `core/runners/python_runner.py` 的 `_ENV_ALLOWLIST` 与 `_safe_env`）。已知未管控面：网络出站、文件系统写位（护栏外）、解释器目录内的旁路可执行文件——单人场景按可接受风险对待，材料见 `docs/insights/sandbox-network-identity-path-material-20261006.md`（F-2/F-5/F-6）与 `docs/insights/l927-11-fs-constraint-adjudication.md`（F-1 文件系统）。
- **公开部署（`RUNNER_SECURITY_MODE=public` 或 `PUBLIC_DEPLOY=1`）**：执行器**直接拒绝运行学生代码**（`core/runners/base.py` 的 `check_security`），只保留浏览与讲解。这是当前唯一支持的公开姿态；「公开环境受控执行」所需的资源限额（`docs/insights/sandbox-resource-limits-design-20261006.md`）、出站管控与身份隔离均属未落地的安全面清单，放开前必须逐项补齐。

不要把本系统暴露到公网或多人共用环境后依赖沙箱护栏充当安全边界——那是它明确不提供的保证。

## 当前能力亮点（v0.6.5）

- **成就系统**：21 枚徽章，涵盖打卡、语言、路径与特殊成就。
- **学习热力图**：13 周（91 日格）活动日历可视化。
- **双模式**：桌面 app 与 Streamlit 网页共用同一套核心与数据。
- **沙箱执行**：本地运行用户代码，支持多种语言并带安全与超时边界。
- **诊断与报告**：生成系统报告、路径诊断与学习面板视图。

## 验证

```powershell
# 属性标注（l927-32，2026-09-28 逐条实测副作用后追加；口径见 docs/insights/l927-32-note.md）：
#   只读＝零写盘可夜跑 ／ 写盘＝会落盘 ／ 需日间＝连生产库或起进程，夜桥禁照块跑
pytest                           # 单元与回归测试 —— 只读（实测仅写 .pytest_cache/ 与 __pycache__）｜全量约 147s（含 python 子集 152s 口径见 l-pytest-1025），可夜跑
python scripts/health_check.py   # 环境健康检查 —— 只读（实测仓内零文件变化、生产库 sha 不变）｜可夜跑
python scripts/smoke_boot.py     # 快速启动冒烟测试 —— 起进程（绑 127.0.0.1:8599，脚本自带 terminate）｜需日间，夜桥禁跑
python scripts/perf_baseline.py  # 性能基线 —— 连生产库（无参 ProgressDAO()，默认库 data/progress.db；连接期生成临时 -wal/-shm 侧车）｜需日间
python scripts/audit_content.py  # 题库内容审计 —— 只读（实测 rc=0 零写盘）｜可夜跑
python scripts/backup_data.py    # 学习数据备份 —— 写盘＋删档（写新 zip、默认 --keep 5 轮换删最旧备份，并对生产库做 WAL checkpoint）｜需日间，夜桥禁跑
python scripts/prune_old_data.py # 过期数据清理 —— 连生产库；默认干跑不删行，加 --apply 即 DELETE＋VACUUM 删数据行｜需日间，夜桥禁跑
python scripts/generate_system_report.py # 系统报告 —— 只读（实测零写盘，只打印指标；--strict 会走 pytest 收集，慢）｜可夜跑
python scripts/validate_content.py # 内容校验器 —— 只读（content/ 全量 yaml：解析＋练习 schema 必填字段＋basename 同名三面计数；--domain 过滤域）｜可夜跑
```

## 目录

```text
app.py                     Streamlit 入口
launcher.pyw               桌面 app 启动器（PyWebView 套壳，被桌面快捷方式调用）
start.bat                  浏览器模式启动脚本（建 venv → 探端口 → streamlit，独立于 launcher）
requirements.txt           运行依赖清单
requirements-freeze.txt    实测锁定版本快照
pytest.ini                 pytest 配置（testpaths / python_files / -ra）
.coveragerc                覆盖率统计口径（branch=True，omit .venv/tests/datasets）
.gitignore                 忽略规则（进度库、*.log、.venv 等；**没有** logs/ 这条）
plan.md                    前端人体工学改造计划（固化目标与内容口径的在册依据）
README.md                  本文件
.streamlit/                Streamlit 运行时配置（config.toml：回环绑定、极简工具栏）
assets/                    图标与启动画面（app.ico / app.png）
core/                      判题、AI、进度、成就、推荐、报告等核心模块
core/runners/              Python / SQL / R 沙箱运行器
ui/                        Streamlit 页面与组件
content/                   python / r / sql / agent_dev 题库与知识点
content/paths/             学习路径定义（YAML，与 README「学习闭环」的路径数同源）
content/datasets/          Python 练习用的示例数据（CSV ＋ 生成脚本；PythonRunner 判题时整树只读挂载，
                           l1023-019 档核正：唯一消费方＝python 题面，SQL/R runner 零引用）
                           hr_recruitment/hr_survey 两件＝确定性测试夹具资产（l1006-05 案B转正登记：
                           tests/test_hr_dataset_determinism.py md5 硬钉，题面暂未消费，hr 族扩题可直接引用）
                           l1025-001..003 扩容：research_data/survey_data/ml_dataset/sales_data 四件
                           ＝statsmodels/sklearn_advanced/real_world 补题批2 数据基座（确定性 seed=42）
scripts/                   健康检查、备份、审计、性能与维护脚本（含 1 个 PowerShell 件）
tests/                     测试套件
docs/                      系统报告与巡检留痕 insights/
data/                      本地学习数据（不进入 Git，`.gitkeep` 占位除外；日志也落这里）
logs/                      空目录，全仓零写方（来历未考；日志实际写在 data/*.log）
```
