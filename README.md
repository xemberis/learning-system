# 编程 + Agent 开发学习平台（0.6.5）

面向中文零基础用户的 **Python · SQL · R · Agent 开发** 交互式学习系统，当前版本 v0.6.5。提供桌面 app 与网页双模式，覆盖讲解、练习、AI 点评、错题本、成就、热力图和学习报告。

查看四门课的判题边界和核验范围。[Python](docs/judge-audit-python.md) · [SQL](docs/judge-audit-sql.md) · [R](docs/judge-audit-r.md) · [Agent 开发](docs/judge-audit-agent.md) · [文档索引](docs/INDEX.md)

## 第一批试学

在「学习路径」打开「AI 产品开发与质量验收」，再选单元。Streamlit 版也可从首页点「进入试学」。18 道新题包含 8 道 API 与 JSON、5 道重复提交验收和 5 道心理学评分量规。18 道原题仅供补基础。新题在本机核对。系统检查选择题，主观解释需学员按量规自行核对自己的证据与理由。A08、B05 和 E09 当日可预演，本单元前置题各首次通过满 48 小时后开放不同材料的正式复测。

C++ 课件与运行器已从本仓可运行版本移除，原课件保留在历史归档。旧成绩仍计入历史并随备份迁移。下架题缺少可用题面或运行条件，因此不会进入现行课程进度和复习队列。 [C++ 历史归档](https://github.com/xemberis/learning-system/tree/archive-cpp-20261221/content/cpp)

## 技术架构

- **现代桌面与网页工作台（Track B 默认）**：FastAPI（`api/app.py`）+ React / TypeScript / Vite + 自托管离线 Monaco Editor + 可拖拽分栏（`frontend/`），保留 Streamlit 入口（`app.py`，`LS_UI_MODE=streamlit` 可切回）
- PyWebView 桌面套壳（`launcher.pyw`）
- 本地文件存储学习进度、错题、事件与数据导出
- 沙箱运行器执行 Python / SQL / R 练习
- 通过仓外配置的 AI 脚本提供讲解、点评与开放题评分
- `scripts/` 提供健康检查、备份、审计、性能基线与冒烟测试工具

学习数据默认保存在本机数据目录；数据库、环境文件、日志（`data/launcher.log`、`data/api.log`、`data/streamlit.log`）和虚拟环境均被 Git 忽略，不会上传到 GitHub。`logs/` 空目录已清理并加入 `.gitignore`。

## 环境要求

- Python 3.10+
- pip
- 桌面模式需要 PyWebView 和可用的 WebView2 运行时

安装依赖：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts/health_check.py
```

R 练习执行需要本机可用的 `Rscript`。健康检查会提示缺少的运行环境。

## 启动

> 安全说明：服务默认仅监听 127.0.0.1（回环），不暴露局域网。

### 方式 A — 桌面 app（推荐日常使用）

```powershell
powershell -ExecutionPolicy Bypass -File scripts/create_shortcut.ps1
```

双击桌面「编程学习平台」快捷方式。它优先用 `.venv\Scripts\pythonw.exe` 运行 `launcher.pyw`，再打开 PyWebView 窗口。存在 `frontend/dist/index.html` 时，启动器默认用 uvicorn 启动 FastAPI 并提供 React 界面。缺少该产物或设置 `LS_UI_MODE=streamlit` 时改用 Streamlit。

### 方式 B — 浏览器

```powershell
.\start.bat
```

`start.bat` 从 8511 起寻找空闲端口，调用 `scripts/run_local.py`，按同样条件选择工作台或 Streamlit，并打开本机浏览器。首次使用请先装好依赖。要直接开发旧版 Streamlit 界面，可用 `.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1 --server.port 8511`。

直接用桌面启动器或 `start.bat` 时，工作台使用已有的 `frontend/dist/`，修改源码不会自动更新该目录。开发现代界面时，先在仓库根用 `.\.venv\Scripts\python.exe -m uvicorn api.app:app --host 127.0.0.1 --port 8511 --reload` 启动后端，再在 `frontend/` 安装 npm 依赖并执行 `npm run dev`。开发页面默认监听 `http://127.0.0.1:5173`。 [前端配置](frontend/vite.config.ts)

### 暂时不使用 AI

侧栏的「学习诊断」提供 6 道离线题。提交后先看错题解析，点「去学」直接打开相关讲义和练习，再点「返回诊断解析」继续回顾。最近一次选择会随本机学习记录一起导出。公开部署时，诊断结果仅保存在当前会话。

打开「暂停 AI 服务」后，本会话的运行题仍按本机样例判定并记录进度。提问、变式和 AI 开放题评分会暂停。离线自评仍可做。当前题的草稿可在本机保存，刷新页面后可以手动恢复。

从首页「找题与草稿」或侧栏「查找练习」按专题、题名、题号、标签和题面跨课程检索。用空格组合关键词，选择课程和学习状态，或打开「只看无需 AI 评分的题目」。筛选「本机草稿」可从保存时间最近的题开始，打开原题后预览、替换或撤销。已下架的题仍能查看保留的草稿。返回找题结果会保留搜索词和页码。

判题完成但写入失败时，可在原题重试保存。若已切换到其他页面，展开顶部「待保存判定」，核对原提交后点「补存这次判定」。补存不会重新执行代码或请求 AI。待保存判定只在当前会话中保留，请在刷新或退出前补存。

在练习页打开「提交历史」，可按是否通过筛选，查看原作答并对比编辑区和之前的版本。替换后可在继续编辑前撤销一次。查看、替换和撤销都不会执行提交，也不会改动手动保存的草稿。错题本可展开「上次作答」查看已保存的原点评，也可按课程筛选并用空格组合题名、专题和题号中的关键词。

在错题本打开「仅看可重做」可隐藏已下架的错题。关闭 AI 时，也会隐藏需要模型评分的开放题。「弱项专练」和搜索结果中的重做会沿用专题或已有筛选。复习队列会跳过旧题，「从最早到期开始」直接找仍可复习的到期题。当前 React 源码会在所选范围没有可练题时禁用相应入口，附带的旧静态包可能仍显示可点的按钮。

首页、学习面板和报告的课程进度只统计现有题目。历史记录仍可导出，累计提交包括旧题，原有徽章保留。

在学习面板的「13 周学习热力图」点有记录的日期，可查看当天的提交和结果，仍在题库的题目可打开继续练习。Streamlit 版的「按日期回看提交」还可筛选通过状态并展开原代码和反馈。

若希望每次打开页面都不启用模型，在启动服务的 PowerShell 窗口设置 `$env:LS_AI_OFFLINE = '1'`。撤销时在新窗口正常启动即可。该开关只管理应用自身的 AI 请求，不改变代码运行器的网络权限。详见[练习、草稿和 SQL 判题说明](docs/optimization-20261212.md)。

AI 功能另需可用的仓外 `LLM_SCRIPT` 及其依赖和服务配置。默认脚本路径为 `D:/code/scripts/llm_call.py`，仓库不附带该脚本。`start.bat` 会设置这个默认值。如使用其他路径，可先设置 `LLM_SCRIPT`，再通过桌面启动器或 `scripts/run_local.py` 启动。锁定依赖清单包含 `openai`。 [配置入口](core/config.py)

## 学习闭环

- 4 门课程分别记录进度，403 题、78 知识点、7 条学习路径（三项计数会随题库与 `content/paths/` 扩充变动，逐数字的复跑命令与对账见 `docs/insights/learn-readme-numbers-20260922.md`；补题需同批同步的等值点清单见 `plan.md`「题库内容规范」）。
- 运行题按测试样例核对输出或结果。AI 开放题按量规评分。离线自评题由学员独立核对主观解释。程序结构、绘图产物或推理步骤是否参与自动验收，以各题的判法为准。
- AI 出变式题、自适应间隔复习、学习面板、报告导出、AI 进展自查。
- 开放题记录分维度评分。若系统按规则改变模型的评审建议，反馈会分别显示最终判定、原因和保留的原点评。历史反馈沿用当时记录。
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
- **双模式**：桌面 app 与浏览器共用同一套核心和本机学习数据，可切换到 Streamlit 界面。
- **沙箱执行**：本地运行用户代码，支持多种语言并带安全与超时边界。
- **诊断与报告**：生成系统报告、路径诊断与学习面板视图。

## 验证

CI 使用 Python 3.12 和 `requirements-lock.txt`。本机可先安装同一依赖清单，再用独立临时库做定向验证。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
$scratch = Join-Path ([System.IO.Path]::GetTempPath()) ('learning-system-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $scratch | Out-Null
$env:LS_TEST_MODE = '1'
$env:LS_PROGRESS_DB = Join-Path $scratch 'progress.db'
$env:LS_AI_OFFLINE = '1'
.\.venv\Scripts\python.exe -X utf8 -B -m pytest -q -p no:cacheprovider tests/test_content_parity.py tests/test_readme_reconcile.py tests/test_open_grade_evidence.py
```

默认 `pytest` 会收集 `tests/`。冷启动、判题重放、重复结算与连续打卡的隔离用例只对自建临时默认库及其侧车比较字节指纹。测试态仍拒绝连接真实默认库或它的文件别名，路径解析和身份判断可能核对文件元信息。若连元信息也必须避开，请在没有个人库的独立工作副本中运行测试。独立题库结构检查可用 `python scripts/validate_content.py`。 [测试配置](pytest.ini)

`scripts/smoke_boot.py` 会用临时库启动 Streamlit 并探测回环端口 8599。`scripts/perf_baseline.py` 和 `scripts/prune_old_data.py` 未指定库时会打开默认库。清理脚本加 `--apply` 会删除旧数据。`scripts/backup_data.py` 固定操作 `data/progress.db`，创建备份时默认只保留最近 5 份。常规 pytest 中的备份、清理与性能用例使用临时库或替身，直接运行对应维护命令另有副作用。

## 目录

```text
app.py                     Streamlit 入口
launcher.pyw               桌面 app 启动器（PyWebView 套壳，被桌面快捷方式调用）
start.bat                  浏览器启动脚本，经 scripts/run_local.py 选择 FastAPI 或 Streamlit
requirements.txt           运行依赖清单
requirements-freeze.txt    实测锁定版本快照
pytest.ini                 pytest 配置（testpaths / python_files / -ra）
.coveragerc                覆盖率统计口径（branch=True，omit .venv/tests/datasets）
.gitignore                 忽略规则（进度库、*.log、logs/、.venv 等）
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
```
