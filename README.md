# local-sysadmin MCP server (v4.7.0)

本地 Windows 系统管理 + ANSYS 有限元自动化 MCP 服务（Python、stdio JSON-RPC 2.0）。
v4.0.0 在原有环境变量 / 许可证诊断 / APDL 批处理基础上，补齐了 **Workbench 2021 R1 界面流程的全套无头自动化**、**矩形杆轴向拉伸参数化算例**、**实验报告自动生成** 与 **源文件打包**；v4.1.0 将 `wb_run_axial_bar_experiment` 调整为与手工 GUI 同构的建模方式（实体位于草图原点、不建命名选择、六面 Sizing 网格控制、按几何面拾取约束与载荷），并不再导出云图截图。v4.2.0 针对实验 2 暴露的问题加固：报告模板严格合规校验、实验 2 三点弯报告生成、无摩擦模型总变形/定向变形防呆、`.rst` 结果摘要、提交包与文件夹审计、Workbench 打开前自动清理残留 `.lock` / `journal2.wbjn`。v4.3.0 是一次质量加固：路径配置环境变量化、超时终止进程树、报告合规新增 run 级格式/黄色底纹/修订检查、`report_build_exp2` 无条件校验挠度与跨中 Y 位移一致并参数化模板与辊径、`fea_rst_summary` 改为跨中带挠度并泛化应力分量/载荷步/全轴刚移统计、打包校验成员集合一致、`check_fea_submission` 实验号可配置，并补齐 pytest 测试套件与 CI。v4.4.0 针对“报告插图必须为真实屏幕截图、禁止软件导出图”的硬性要求全面加固：新增 `figure_gate` 模块与 3 个工具（截图脚本生成、截图裁剪与清单、截图溯源审计）；`report_build_exp1` / `report_build_exp2` 嵌入图片前强制校验 `figures_manifest.json`，导出图、缺几何图、时间未刷新导致的重复截图、尺寸不足、哈希过期一律拒绝；`check_fea_submission` 将 wbpj 内部项目名与文件名不一致升级为严重问题、新增超大/缺失 `.rst` 提示，并在提供清单时执行截图溯源审计；新增 17 项测试，共 59 项。v4.6.0 增加通用只读工程审计 `wb_audit_fea_project`（`fea_audit.py`）：固定检查工程外部材料/文件引用、`.files.backup`/`_ProjectScratch`/`.lock`/崩溃日志残留、EngineeringData/MatML 材料、几何 `.scdoc` 与 `file.rst`，再由调用方传入 JSON 规格比对材料属性/塑性表、几何包围盒、位移边界、固定支撑、求解开关/子步、结果对象名与必需文件名通配符，不硬编码任何具体实验题号或数值。v4.7.0 加固求解后与交互安全：审计解析 `solve.out` 完成标记/ERROR 计数与 `file0.err` 的 ERROR 块，检测 `file.rst` 早于 `ds.dat` 的陈旧结果并在日志缺完成标记时报错；`wb_run_axial_bar_experiment` 默认拒绝覆盖已有工程，遇到 `.lock` 直接拒绝操作；打包提示明确禁止在 Workbench 打开时删除 `.lock`。

## 目录

| 文件 | 作用 |
|---|---|
| `server.py` | MCPServer 入口，注册全部工具 |
| `ansys_common.py` | ANSYS 求解器路径、许可证路径、批处理 `_run_solver`、输出解析 |
| `fea_axial.py` | `fea_axial_bar_static`（SOLID185 参数化拉伸） |
| `fea_workbench.py` | Workbench 批处理日志 + SpaceClaim 建模脚本 + Mechanical Python 脚本 + 求解审计 |
| `fea_exp2_report.py` | 实验 2 三点弯报告生成（只写标黄项 + 自动代入过程 + 合规校验） |
| `fea_audit.py` | 通用 Workbench 工程只读审计：工程自洽性/外部引用/残留目录 + 可选 JSON 规格校验（材料/几何/边界/求解设置/结果项） |
| `figure_gate.py` | 截图溯源闸门：生成只做窗口屏幕抓取的 Mechanical 脚本、裁剪并写 `figures_manifest.json`、审计导出图/缺图/重复截图/尺寸/哈希 |
| `report_compliance.py` | 报告模板标黄字段清单、严格模板合规校验 |
| `rst_reader.py` | ANSYS POST1 批处理读取 `.rst`：跨中带定向位移/选定应力分量/全轴刚移统计/总变形对照 |
| `office_report.py` | 实验 1 报告模板填充、截图插入、高亮清除 |
| `packaging.py` | `.wbpj` + `_files` 等源文件压缩、成员集合与字节校验、提交物审计 |
| `requirements.txt` | Python 依赖 |
| `pyproject.toml` | 项目元数据、pytest 配置、`dev` 可选依赖 |
| `tests/` | pytest 单元测试（74 项，不依赖 ANSYS，可在 CI 运行） |
| `.github/workflows/ci.yml` | GitHub Actions：Python 3.11 / 3.13 下安装、pytest、compileall |

## 安装（默认清华源）

**默认使用清华 PyPI 镜像 `https://pypi.tuna.tsinghua.edu.cn/simple` 安装依赖。**

PowerShell 一键安装（调用 `uv`，默认索引即清华源，可通过 `-IndexUrl` 覆盖）：

```powershell
.\install.ps1 -Python "C:\Python313\python.exe"
```

等价命令：

```powershell
uv pip install --python "C:\Python313\python.exe" `
  --index-url https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt
```

或直接使用 pip（默认同样指向清华源）：

```powershell
& "C:\Python313\python.exe" -m pip install `
  -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt
```

> 说明：pip 访问清华源若返回 “No matching distribution found”，改用 `uv pip install --index-url https://pypi.tuna.tsinghua.edu.cn/simple` 可正常安装；`install.ps1` 已优先调用 `uv`，失败时回退 pip。

### 注册到 WorkBuddy

`%USERPROFILE%\.workbuddy\mcp.json`：

```json
{
  "mcpServers": {
    "local-sysadmin": {
      "type": "stdio",
      "command": "C:\\Python313\\python.exe",
      "args": ["D:\\mcp-servers\\local-sysadmin\\server.py"],
      "env": { "PYTHONUTF8": "1" },
      "timeout": 60000
    }
  }
}
```

## 环境要求

- Windows + ANSYS 2021 R1，默认安装路径 `D:\Program Files\ANSYS Inc\v211`；路径不再写死在代码里，可用环境变量覆盖：`ANSYS_INSTALL_ROOT`、`ANSYS_VERSION`、`ANSYS_RELEASE`、`ANSYS_SOLVER`、`ANSYS_WORKBENCH_EXE`、`ANSYS_LICENSE_FILE`、`LOCAL_SYSADMIN_FEA_WORKDIR`（旧别名 `FEA_WORKDIR`）。
- 超时处理统一调用 `ansys_common.terminate_process_tree`：Windows 使用 `taskkill /F /T` 结束整个进程树，避免残留 ANSYS 子进程占用许可证与文件锁。
- Workbench 批处理：`Framework\bin\Win64\RunWB2.exe -B -R <journal.wbjn>`，许可证由 `ANSYSLMD_LICENSE_FILE` 注入（默认读取共享目录 `ansyslmd.lic`）。
- 中文版 ANSYS 的默认材料在工程数据中名为「结构钢」（对应英文 Structural Steel，E=200000 MPa、ν=0.30）；Workbench 工作流直接使用该默认材料，不新建材料。

## 工具一览（27 个）

### 基础 / 许可证（5）

| 工具 | 说明 |
|---|---|
| `set_env_var` / `get_env_var` | 读写 User / Machine / Process 级环境变量 |
| `check_tcp_port` | 检测 host:port 连通性 |
| `parse_ansys_license_log` | 汇总最新 `ansyscl*.log` 的签出 feature |
| `verify_license_file` | 检查 `.lic` 是否包含指定 feature |

### APDL 有限元（6）

| 工具 | 说明 |
|---|---|
| `get_fea_environment` | 报告求解器 / 许可证 / 工作目录配置 |
| `fea_run_apdl` | 写入任意 APDL 脚本并批处理求解，解析 `.out` |
| `fea_cantilever_static` | 悬臂梁参数化（BEAM188，矩形 / 圆形截面） |
| **`fea_axial_bar_static`** | **矩形杆轴向拉伸参数化（SOLID185，左端固定 + 右端均匀拉应力），返回最大轴向位移、中部节点应力 / 弹性应变与理论误差** |
| `fea_read_results` | 解析已有作业的 `.out` |
| `fea_list_jobs` | 列出 FEA 工作目录的 `.inp/.out/.rst` |

### Workbench 2021 R1 无头自动化（4）

| 工具 | 说明 |
|---|---|
| **`wb_check_environment`** | 检查 RunWB2、许可证、工作目录与 python-docx / lxml / Pillow 依赖 |
| **`wb_run_axial_bar_experiment`** | **全流程一键执行矩形杆轴向拉伸算例**（内置默认参数仅对应其自带示例，其他题目须自行按步骤操作或调参） |
| **`wb_audit_fea_project`** | **通用工程只读审计**：固定检查外部材料/文件引用（`ANSYS%:%:Disk%:%:盘符...`、非空 `SourceFileReference`）、`.files.backup`/`_ProjectScratch`/`.lock`/崩溃日志残留、`EngineeringData.xml`/`MatML.xml` 材料、几何 `.scdoc` 与 `file.rst`；可选 `spec`（dict 或 JSON 字符串/路径）传入通用要求：材料属性与 `isotropic_hardening` 塑性表、`geometry.expected_extents_mm` 包围盒、`displacement` 轴向/值、`fixed_support`、`analysis_settings`（大变形/自动时间步/子步 initial/minimum/maximum）、`result_objects` 名称、`required_globs` 文件通配符、`require_results_file`；不内置任何具体实验题号、尺寸或材料数据 |
| **`wb_run_journal`** | 批处理执行任意 Workbench 日志脚本，可打开已有 `.wbpj`；不碰交互式 GUI，不删除 `.lock`，工程在 Workbench 中打开时直接报错提示先手工关闭 |

`wb_run_axial_bar_experiment` 一次调用完成：

1. **SpaceClaim 几何（在 Workbench 几何容器内执行 Python 脚本）**：`BlockBody.Create` 生成 `L×b×h` 长方体（沿 X），起始角点由 `origin_x / origin_y / origin_z` 指定（默认 2, 0, 2 mm，与手工草图一致）；保留默认实体名，不创建命名选择。
2. **Mechanical 前处理（Mechanical Python 脚本）**：对全部 6 个面插入 `Sizing` 网格控制（`ElementSize = mesh_size`，默认 5 mm）；`Fixed Support` 以几何面选择绑定 X 最小端面；`Force` 以几何面选择绑定 X 最大端面，`DefineBy = Components`，`XComponent = F`。
3. **结果项**：定向变形（X 轴）、总变形、法向应力（X 轴）、法向弹性应变（X 轴）。
4. **求解与读数**：`Solution.Solve(True)`；读取结果对象 Minimum / Maximum / Average；通过结果 `PlotData` 筛选 X 位于杆件中点 ±1% 跨长的节点，取平均作为**中部探针值**（与 GUI 探针一致）。
5. **返回值**：项目路径、耗时、面 ID 与所选的固定 / 加载面、Sizing 控件信息、网格节点 / 单元数、各项结果（SI 与 mm/MPa 换算）、理论值、相对误差。不导出云图截图，报告所需图片需另行截取。

输出目录结构：

```
<workdir>/<project_name>/
  <project_name>.wbpj
  <project_name>_files/
  geometry.py mechanical.py <project_name>.wbjn
  out/mech_result.txt
```

### 报告与交付物（9）

| 工具 | 说明 |
|---|---|
| **`report_build_exp1`** | 复制实验报告模板 → 填姓名/学号/班级、参数表、理论计算（含代入推导行）、结果空位、结果对比表（理论值 / ANSYS 值 / 相对误差）→ 强制校验 `figures_manifest.json`（截图溯源，导出图拒绝）→ 按占位符顺序插入 5 张截图（geom / dir / stress / strain / total）→ 保存并复查未填占位符 |
| **`report_remove_highlight`** | 清除 `.docx` 黄色高亮底纹；`only_text="示例班级"` 时仅清除含该文字的段落（保留其余高亮），默认原地修改 |
| **`package_fea_deliverables`** | 将 `.wbpj`、`*_files/`、几何 `.scdoc`、结果图片等打包为 `.zip`；自动跳过旧 zip、`.lock`、`session_files/journal2.wbjn`、`~$`、`*.tmp`，并做 `testzip` + 逐成员 SHA-256 与磁盘一致性校验，同时要求归档成员集合与待打包文件完全一致（缺成员、重复成员名、多余成员均报错） |
| **`report_list_answer_fields`** | 列出模板/报告中所有黄色高亮可填字段（段落与表格单元格），同时识别 `w:highlight val="yellow"` 与黄色底纹 `w:shd`，明确"只允许改标黄项"的边界 |
| **`report_validate_template`** | 严格比对报告与模板：只允许标黄字段、锚定插入的代入过程、作答替换的设问段、截图占位不同；同时比对非作答内容的 run 级格式 `w:rPr`，并拒绝报告引入修订标记（`w:ins`/`w:del` 等）；输出 PASS/FAIL 与全部违规项 |
| **`report_build_exp2`** | 实验 2 三点弯报告一键生成：只写标黄项、自动生成 4 行代入过程与几何说明、**嵌入前强制校验 `figures_manifest.json`**（4 张视图必须均为真实窗口截图，导出图/缺图/重复截图拒绝）、嵌入 4 张真实截图、计算理论值与误差；**无条件校验** `deflection_mm == |midspan_y_mm|`（不再依赖是否传入总变形）；辊径/辊长/压头尺寸与中心位置、模板锚点标签均可参数化（`template_spec`）；保存后自动跑严格合规校验 |
| **`check_fea_submission`** | 交付前审计文件夹或 `.zip`（只读）：命名 `学号-姓名-实验N`（N 由 `experiment_no` 指定，默认 2）、缺件（报告/几何/工程）、残留 `.lock` / `journal2.wbjn` / `.files.backup` / `_ProjectScratch`、`wbpj`/`designPoint.wbdp`/`EngineeringData.xml` 中指向工程外部的材料/文件引用、`wbpj` 内 `$(ProjectName)_files` 引用完整性与内部项目名、他人学号残留、超大/缺失 `file.rst` 提示；可选 `required_geometry_pattern` 指定必须匹配的几何文件名通配符；以及可选 `figures_manifest.json` 截图溯源审计 |
| **`fea_capture_script`** | 生成只做窗口屏幕抓取的 Mechanical Python 脚本：几何视图 + 各结果对象（`result_name` + `time_s`），进程内 `System.Drawing.CopyFromScreen`，**不调用任何视图导出 API**；结果截图严格按 `DisplayTime → EvaluateAllResults → Activate → pump → snap` 顺序，避免显示时间不刷新 |
| **`fea_finalize_figures`** | 将原始窗口抓屏按 `crop_box=[左,上,右,下]` 裁成**纯图形视口**（去掉标题栏、菜单、功能区、模型树、停靠的图形/表格面板、状态栏与任务栏），写入最终图与 `figures_manifest.json`（method / view / time_s / crop_box / width / height / sha256），随后自动跑截图溯源审计 |
| **`fea_audit_figures`** | 审计 `figures_manifest.json`：所有视图图（几何、云图、探针）必须是真实窗口屏幕截图；导出图（ExportImage 等）、缺少几何图、小于 1000×400、哈希不一致、内容完全相同的重复截图（时间未刷新）均判不合格；仅 curve / load_disp 类键允许为数据绘图 |
| **`wb_audit_solution`** | 不打开 GUI 审计已求解工程：解析 `ds.dat` / `solve.out` / `file0.err`，报告网格、几何包围盒、材料（含 MatML 材料名与 MISO 塑性表行数）、接触、位移边界与固定支撑、求解设置（`nlgeom`/`autots`/`nsub`）、求解 ERROR 与收敛子步；识别无摩擦导致的零刚度方向（小主元），明确警告总变形含任意刚体平移、不得当挠度 |
| **`fea_rst_summary`** | 调用 ANSYS POST1 批处理读取 `.rst`：按试样包围盒选取节点，报告挠度取**跨中 X 带内**定向位移最大绝对值（同时给出全局最大值作对照）；应力分量可选 `SX/SY/SZ/SXY/SYZ/SXZ`，可指定载荷步 `load_step` 与跨中带半宽 `midspan_tol_mm`；对 X/Y/Z 三轴都统计最小/最大/均值/标准差以识别刚体平移；空节点集显式报错而非除零 |


新增工具与对应问题（v4.2.0）：


| 工具 | 对应问题 |
|---|---|
| `report_list_answer_fields` / `report_validate_template` | 报告改动越出标黄项、设问段未作答、截图未替换 |
| `report_build_exp2` | 实验 2 报告重复手工填写易违规；总变形误当挠度 |
| `check_fea_submission` | 提交包命名不规范、缺报告、残留 `.lock`/`journal2.wbjn`、改名后引用失效、残留他人学号 |
| `wb_audit_solution` | 无摩擦接触导致 Z 向零刚度、总变形被刚体平移放大；求解日志 6 条 ERROR 是否为故障 |
| `fea_rst_summary` | 从 `.rst` 直接区分定向变形与总变形并给出报告应填的挠度 |

## 通用工程审计与自洽性（v4.7.0）

`wb_audit_fea_project` 不绑定任何具体实验，固定检查 + 可选 JSON 规格检查：

1. **工程自洽（始终检查）**：拒绝 `designPoint.wbdp` / `.wbdp` / `EngineeringData.xml` 中 `ANSYS%:%:Disk%:%:<盘符或绝对路径>` 的外部材料/文件来源与非空 `SourceFileReference`；检查 `.files.backup`、`_ProjectScratch`、`.lock`、`session_files/*crash*` 残留及 `file.rst` 是否在 MECH 内；列出 EngineeringData/MatML 材料与几何 `.scdoc`。
2. **按规格校验（传入 `spec`）**：
```json
{
  "material": {"name": "示例材料", "youngs_modulus_mpa": 210000, "poisson": 0.28,
               "isotropic_hardening": [[0.0, 200.0], [0.01, 250.0]], "require_unique_id": true},
  "geometry": {"expected_extents_mm": {"X": 12.0, "Y": 12.0, "Z": 80.0}, "tolerance_mm": 0.1},
  "displacement": {"axis": "uz", "value_mm": 3.0, "allow_force_load": false},
  "fixed_support": true,
  "analysis_settings": {"large_deformation": true, "auto_time_stepping": true,
                        "substeps": {"initial": 100, "minimum": 20, "maximum": 500}},
  "result_objects": ["示例结果1", "示例结果2"],
  "required_globs": ["*-几何结构.scdoc"],
  "require_results_file": true
}
```
3. **失效目录与 `file.rst`**：工程目录若出现 `.xxxx_files.backup` 或 `_ProjectScratch`，审计会报错并提示先关闭 Workbench、把备份/临时目录移出工程目录；**不要选择文件系统替换/删除 `file.rst`**，应重新打开求解生成新结果。打包会自动跳过这些目录。
4. **不干扰用户窗口**：`wb_run_journal` 与 `wb_run_axial_bar_experiment` 检测到 `.lock` 即报错提示先手工关闭工程，不自动删 `.lock`、不关闭/重启 Workbench；后者默认拒绝覆盖同名已有工程。
5. **求解后健康检查**：解析 `solve.out` 的 `ANSYS RUN COMPLETED` 与 `NUMBER OF ERROR MESSAGES ENCOUNTERED`、`file0.err` 的 `*** ERROR ***` 块，并比较 `file.rst` 与 `ds.dat` 修改时间；求解报错、未完成或结果文件陈旧均判为严重问题。

## 截图规范（v4.4.0，强制）

报告中的软件视图图片（几何模型、各类云图、探针图）**只允许真实屏幕截图**，任何软件导出的视图图片（如 `ExtAPI.Graphics.ExportImage`）都直接判为不合格：

1. **不要占用用户桌面**：Workbench GUI 只在电脑操作插件的隔离会话（`child_session`）中启动，通过 `open_app` 打开工程，窗口截屏在 Mechanical 进程内完成；不要在自己本机桌面开 Workbench，也不要自造隐藏桌面。
2. **每个占位图都要截**：几何视图与全部结果图（含不同载荷/时间水平）都要在截图表内；几何图漏截、沿用旧导出图会被 `fea_audit_figures` 判缺图。
3. **截图脚本用工具生成**：`fea_capture_script` 产出的脚本固定 `DisplayTime → EvaluateAllResults → Activate → pump → snap` 顺序，先设时间再求值再激活；脚本中不存在任何导出 API。
4. **只保留纯图形视口**：截图不得带四周的菜单栏、工具栏、模型树、停靠面板与状态栏。`fea_finalize_figures(raw_dir, out_dir, specs, crop_box=[左,上,右,下])` 裁出视口并写出 `figures_manifest.json`；`crop_box` 需按本机窗口布局用参数传入（示例见工具说明）。
5. **报告构建强制校验**：`report_build_exp1` / `report_build_exp2` 在嵌入图片前调用 `figure_gate.require_valid_figures`，默认在 `images["geom"]` 同目录查找 `figures_manifest.json`；无清单、导出图、缺键、路径与清单不一致、重复截图、尺寸不足、哈希过期都会抛 `FigureGateError`，报告不会生成。
6. **交付审计**：`check_fea_submission` 在文件夹顶层发现 `figures_manifest.json` 时自动审计，不合格项计为 Critical，结论为 `ISSUES FOUND`。

## 与“实验 1 全部要求”的对应

| 实验要求 | 对应工具 / 实现 |
|---|---|
| Workbench 项目、SpaceClaim 长方体建模、`.scdoc` 关联 | `wb_run_axial_bar_experiment`（Workbench 批处理内 SpaceClaim 容器 `BlockBody.Create`） |
| 结构钢 E=200000 MPa、ν=0.30 | 工程数据默认 Structural Steel（脚本校验入参 E/ν，其他值拒绝） |
| 网格尺寸 5 mm | `mesh_size` → `Mesh.AddSizing()` 作用于全部 6 个面 |
| 左端固定、右端 800 N 拉力 | 几何面选择（X 最小 / X 最大端面）+ `AddFixedSupport` / `AddForce` 分量 |
| 定向变形 / 总变形 / 法向应力 / 法向弹性应变 | 四个 `Add*` 结果对象，求极值 / 平均值 / 中部探针值 |
| 探针读取杆件中部值 | `PlotData` 中点截面节点平均 |
| 参数化矩形杆拉伸算例 | `fea_axial_bar_static`（APDL SOLID185） |
| 报告生成、插图、误差表 | `report_build_exp1` |
| 源文件压缩包 | `package_fea_deliverables` |

## 已知限制

- 默认仍按 Windows + ANSYS 2021 R1 路径解析，但已支持环境变量覆盖（见「环境要求」），无需再改源码即可迁移安装位置或版本。
- Workbench 版本/界面语言影响：脚本基于 21.1 的 Mechanical Python API；默认材料名称随语言本地化，但脚本不依赖材料名字符串。
- 不直接解析二进制 `.rst`；结果通过 Mechanical 求解器 API 与 APDL 输出读取（等价且更可靠）。
- `wb_run_axial_bar_experiment` 不导出云图 / 模型截图，报告所需图片必须用真实窗口截屏（见「截图规范」）；`fea_capture_script` 生成的脚本需在隔离会话中、打开已求解的 Mechanical 工程后执行。
- `wb_run_axial_bar_experiment` 仅针对矩形杆轴向拉伸，其他载荷/约束请用 `wb_run_journal` 自定义日志脚本。
- 报告生成依赖模板中的标黄字段、占位文本（`______`、`【在此插入……】`）与锚点（`代入本组数据：`）；实验 2 的锚点/表头/标签已可通过 `template_spec` 覆盖，其他模板仍需先保证上述结构，再可用 `report_list_answer_fields` 核对。
- `fea_rst_summary` 需要调用 ANSYS POST1 批处理读取 `.rst`，单次约 20 s（含许可证签出）。
- 报告合规校验对 run 级格式的比对以"非作答段落的 run 序列一致"为准；若手工在 Word 中拆分/合并 run 但视觉不变，也会被判为格式变化（属预期保守策略）。
- 单元测试不调用 ANSYS / Workbench，只覆盖纯逻辑、合成 docx、合成日志与进程树终止；真实求解链路由本机实测验证。

## 测试与 CI

```powershell
python -m pip install -r requirements.txt pytest
python -m pytest -q          # 62 passed
```

`.github/workflows/ci.yml` 在 Ubuntu 上以 Python 3.11 / 3.13 执行 `pip install -e ".[dev]"`、`python -m pytest` 与 `python -m compileall -q .`。

## 版本记录

- **v4.7.0**（2026-12-31）：加固求解后审计与交互安全：`wb_audit_fea_project` 解析 `solve.out` 的完成标记/ERROR 计数、检查 `file0.err` ERROR 块和 `file.rst` 相对 `ds.dat` 的陈旧结果；`wb_run_axial_bar_experiment` 增加 `.lock` 拒绝与默认不覆盖已有工程（`overwrite`）；打包锁文件提示改为关闭 Workbench 后再清理；测试 70 → 74 项。
- **v4.6.0**（2026-12-31）：把审计改为通用实现（`fea_audit.wb_audit_fea_project`，替代上一版绑定具体题号/材料数值的 `fea_exp3.py`）：固定检查工程外部引用与残留目录，材料/几何/位移/固定支撑/求解设置/结果对象/必需文件全部通过 `spec` JSON 参数传入；`check_fea_submission` 去掉题号特判，几何命名要求改由通用 `required_geometry_pattern` 指定；`wb_run_journal` 遇 `.lock` 拒绝运行且默认不清理；新增通用测试 70 项。


- **v4.4.1**（2026-12-31）：`report_remove_highlight` 与 `report_compliance` 统一黄色判定：只清除 `w:highlight val="yellow"` 与黄色 `w:shd`（含目标文本所在表格单元格底纹），不再误删非黄色高亮与 `fill="auto"` 底纹；`only_text` 同时作用于匹配文字所在段落与单元格；临时文件异常时清理；修复 `wb_audit_solution` 应力范围/均值缺项时的格式化崩溃与重复统计、`rst_reader` 统计节点数未输出、文件句柄未关闭及未使用导入；README 清除具体实验数据与个人班级示例。测试 59 → 62 项。

- **v4.4.0**（2026-12-30）：截图溯源强制化（针对实验 3 报告违规使用导出图、漏截几何图、截图时间未刷新、重复截图、整窗截图带菜单栏未裁剪等问题）：新增 `figure_gate.py` 与 `fea_capture_script` / `fea_finalize_figures` / `fea_audit_figures`；`fea_finalize_figures` 支持 `crop_box` 裁成纯图形视口（去掉菜单/工具栏/模型树/停靠面板/状态栏/任务栏）；`report_build_exp1` / `report_build_exp2` 嵌入图片前强制校验 `figures_manifest.json`（导出图、缺几何图、重复截图、尺寸不足、哈希过期一律拒绝）；`check_fea_submission` 把 wbpj 内部显示名与文件名不一致升级为严重问题，新增超大/缺失 `.rst` 提示与截图清单审计；测试 42 → 59 项。
- **v4.3.0**（2026-12-29）：质量加固（全部 8 项）：① `report_build_exp2` 挠度防呆改为无条件校验 `deflection == |mid-span UY|`；② `report_compliance` 增加 run 级 `w:rPr` 比对、黄色底纹 `w:shd` 识别与剥离、修订标记（`w:ins`/`w:del` 等）检测；③ `fea_rst_summary` 改为跨中带挠度、应力分量/载荷步/跨中带半宽可配、X/Y/Z 全轴刚移统计、空节点集保护；④ 新增 `tests/` 42 项 pytest 与 `pyproject.toml`；⑤ ANSYS 路径/版本环境变量化（`ansys_common.py`），`server.py` 去掉重复定义；⑥ 模板锚点/标签 `template_spec` 化、辊径/压头/中心位置参数化、`check_fea_submission(experiment_no=...)`、打包校验成员集合一致；⑦ 超时终止进程树（`taskkill /F /T` / `killpg`）覆盖 APDL、Workbench、POST1；⑧ 新增 GitHub Actions CI。
- **v4.2.0**（2026-12-25）：针对实验 2 问题加固。新增 `report_compliance`（标黄字段清单、严格模板合规校验）、`fea_exp2_report.report_build_exp2`（只写标黄项 + 4 行代入过程 + 几何说明作答 + 4 张截图 + 合规校验 + 总变形防呆）、`rst_reader.fea_rst_summary`（POST1 读取定向位移/应力/Z 向漂移/总变形）、`packaging.check_fea_submission`（命名/缺件/锁文件/wbpj 引用/他人学号审计）与 `package_fea_deliverables` 的 `.lock`/`journal2.wbjn` 过滤与 SHA-256 校验、`wb_audit_solution`（求解日志与零刚度方向审计）、`wb_run_journal` 打开前自动清理残留 `.lock`/`journal2.wbjn`；工具总数 17 → 23。
- **v4.1.0**（2026-12-20）：`wb_run_axial_bar_experiment` 改为与手工 GUI 同构的实现（草图起点 `origin_x/y/z`、默认实体名、无命名选择、六面 Sizing、几何面拾取约束与载荷），移除云图导出；仅保留面选择与载荷相关日志字段。
- **v4.0.0**（2026-12-16）：新增 Workbench 批处理自动化、`fea_axial_bar_static`、报告生成 / 去高亮、源文件打包，工具总数 10 → 17。
