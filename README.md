# local-sysadmin MCP server (v4.2.0)

本地 Windows 系统管理 + ANSYS 有限元自动化 MCP 服务（Python、stdio JSON-RPC 2.0）。
v4.0.0 在原有环境变量 / 许可证诊断 / APDL 批处理基础上，补齐了 **Workbench 2021 R1 界面流程的全套无头自动化**、**矩形杆轴向拉伸参数化算例**、**实验报告自动生成** 与 **源文件打包**；v4.1.0 将 `wb_run_axial_bar_experiment` 调整为与手工 GUI 同构的建模方式（实体位于草图原点、不建命名选择、六面 Sizing 网格控制、按几何面拾取约束与载荷），并不再导出云图截图。v4.2.0 针对实验 2 暴露的问题加固：报告模板严格合规校验、实验 2 三点弯报告生成、无摩擦模型总变形/定向变形防呆、`.rst` 结果摘要、提交包与文件夹审计、Workbench 打开前自动清理残留 `.lock` / `journal2.wbjn`。

## 目录

| 文件 | 作用 |
|---|---|
| `server.py` | MCPServer 入口，注册全部工具 |
| `ansys_common.py` | ANSYS 求解器路径、许可证路径、批处理 `_run_solver`、输出解析 |
| `fea_axial.py` | `fea_axial_bar_static`（SOLID185 参数化拉伸） |
| `fea_workbench.py` | Workbench 批处理日志 + SpaceClaim 建模脚本 + Mechanical Python 脚本 + 求解审计 |
| `fea_exp2_report.py` | 实验 2 三点弯报告生成（只写标黄项 + 自动代入过程 + 合规校验） |
| `report_compliance.py` | 报告模板标黄字段清单、严格模板合规校验 |
| `rst_reader.py` | ANSYS POST1 批处理读取 `.rst`：定向位移/应力/Z 向漂移/总变形对照 |
| `office_report.py` | 实验 1 报告模板填充、截图插入、高亮清除 |
| `packaging.py` | `.wbpj` + `_files` 等源文件压缩、字节校验与提交物审计 |
| `requirements.txt` | Python 依赖 |

## 安装（默认清华源）

**默认使用清华 PyPI 镜像 `https://pypi.tuna.tsinghua.edu.cn/simple` 安装依赖。**

PowerShell 一键安装（调用 `uv`，默认索引即清华源，可通过 `-IndexUrl` 覆盖）：

```powershell
.\install.ps1 -Python "C:\Users\35234\.workbuddy\binaries\python\versions\3.13.12\python.exe"
```

等价命令：

```powershell
uv pip install --python "C:\Users\35234\.workbuddy\binaries\python\versions\3.13.12\python.exe" `
  --index-url https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt
```

或直接使用 pip（默认同样指向清华源）：

```powershell
& "C:\Users\35234\.workbuddy\binaries\python\versions\3.13.12\python.exe" -m pip install `
  -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt
```

> 说明：本机实测 pip 访问清华源会返回 “No matching distribution found”，改用 `uv pip install --index-url https://pypi.tuna.tsinghua.edu.cn/simple` 可正常安装；`install.ps1` 已优先调用 `uv`，失败时回退 pip。

### 注册到 WorkBuddy

`C:\Users\35234\.workbuddy\mcp.json`：

```json
{
  "mcpServers": {
    "local-sysadmin": {
      "type": "stdio",
      "command": "C:\\Users\\35234\\.workbuddy\\binaries\\python\\versions\\3.13.12\\python.exe",
      "args": ["D:\\OpenClaw\\2026-12-10-22-40-10\\mcp-servers\\local-sysadmin\\server.py"],
      "env": { "PYTHONUTF8": "1" },
      "timeout": 60000
    }
  }
}
```

## 环境要求

- Windows + ANSYS 2021 R1，默认安装路径 `D:\Program Files\ANSYS Inc\v211`。
- Workbench 批处理：`Framework\bin\Win64\RunWB2.exe -B -R <journal.wbjn>`，许可证由 `ANSYSLMD_LICENSE_FILE` 注入（默认读取共享目录 `ansyslmd.lic`）。
- 中文版 ANSYS 的默认材料在工程数据中名为「结构钢」（对应英文 Structural Steel，E=200000 MPa、ν=0.30）；Workbench 工作流直接使用该默认材料，不新建材料。

## 工具一览（23 个）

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

### Workbench 2021 R1 无头自动化（3）

| 工具 | 说明 |
|---|---|
| **`wb_check_environment`** | 检查 RunWB2、许可证、工作目录与 python-docx / lxml / Pillow 依赖 |
| **`wb_run_axial_bar_experiment`** | **全流程一键执行实验 1**（见下） |
| **`wb_run_journal`** | 批处理执行任意 Workbench 日志脚本，可打开已有 `.wbpj` |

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
| **`report_build_exp1`** | 复制实验报告模板 → 填姓名/学号/班级、参数表、理论计算（含代入推导行）、结果空位、结果对比表（理论值 / ANSYS 值 / 相对误差）→ 按占位符顺序插入 5 张截图（geom / dir / stress / strain / total）→ 保存并复查未填占位符 |
| **`report_remove_highlight`** | 清除 `.docx` 黄色高亮底纹；`only_text="高242"` 时仅清除含该文字的段落（保留其余高亮），默认原地修改 |
| **`package_fea_deliverables`** | 将 `.wbpj`、`*_files/`、几何 `.scdoc`、结果图片等打包为 `.zip`；自动跳过旧 zip、`.lock`、`session_files/journal2.wbjn`、`~$`、`*.tmp`，并做 `testzip` + 逐成员 SHA-256 与磁盘一致性校验 |
| **`report_list_answer_fields`** | 列出模板/报告中所有黄色高亮可填字段（段落与表格单元格），明确"只允许改标黄项"的边界 |
| **`report_validate_template`** | 严格比对报告与模板：只允许标黄字段、锚定插入的代入过程、作答替换的设问段、截图占位不同；输出 PASS/FAIL 与全部违规项 |
| **`report_build_exp2`** | 实验 2 三点弯报告一键生成：只写标黄项、自动生成 4 行代入过程与几何说明、嵌入 4 张真实截图、计算理论值与误差；拒绝用总变形冒充挠度；保存后自动跑严格合规校验 |
| **`check_fea_submission`** | 交付前审计文件夹或 `.zip`（只读）：命名 `学号-姓名-实验2`、缺件（报告/几何/工程）、残留 `.lock` / `journal2.wbjn`、`wbpj` 内 `$(ProjectName)_files` 引用完整性、他人学号残留 |
| **`wb_audit_solution`** | 不打开 GUI 审计已求解工程：解析 `ds.dat` / `solve.out` / `file0.err`，报告网格、几何包围盒、材料、接触、求解 ERROR 与收敛子步；识别无摩擦导致的零刚度方向（小主元），明确警告总变形含任意刚体平移、不得当挠度 |
| **`fea_rst_summary`** | 调用 ANSYS POST1 批处理读取 `.rst`：按试样包围盒选取节点，输出载荷方向定向位移（跨中挠度）、SX 最大/最小值、全部试样节点 Z 向位移统计（均值/标准差）、总变形及刚体漂移判定 |


新增工具与对应问题（v4.2.0）：


| 工具 | 对应问题 |
|---|---|
| `report_list_answer_fields` / `report_validate_template` | 报告改动越出标黄项、设问段未作答、截图未替换 |
| `report_build_exp2` | 实验 2 报告重复手工填写易违规；总变形误当挠度 |
| `check_fea_submission` | 提交包命名不规范、缺报告、残留 `.lock`/`journal2.wbjn`、改名后引用失效、残留他人学号 |
| `wb_audit_solution` | 无摩擦接触导致 Z 向零刚度、总变形被刚体平移放大；求解日志 6 条 ERROR 是否为故障 |
| `fea_rst_summary` | 从 `.rst` 直接区分定向变形与总变形并给出报告应填的挠度 |

## 与“实验 1 全部要求”的对应

| 实验要求 | 对应工具 / 实现 |
|---|---|
| Workbench 项目、SpaceClaim 长方体建模、`.scdoc` 关联 | `wb_run_axial_bar_experiment`（Workbench 批处理内 SpaceClaim 容器 `BlockBody.Create`） |
| 结构钢 E=200000 MPa、ν=0.30 | 工程数据默认 Structural Steel（脚本校验入参 E/ν，其他值拒绝） |
| 网格尺寸 5 mm | `mesh_size` → `Mesh.AddSizing()` 作用于全部 6 个面，实测 1013 节点 / 144 单元（120×12×6） |
| 左端固定、右端 800 N 拉力 | 几何面选择（X 最小 / X 最大端面）+ `AddFixedSupport` / `AddForce` 分量 |
| 定向变形 / 总变形 / 法向应力 / 法向弹性应变 | 四个 `Add*` 结果对象，求极值 / 平均值 / 中部探针值 |
| 探针读取杆件中部值 | `PlotData` 中点截面节点平均（29 个节点） |
| 参数化矩形杆拉伸算例 | `fea_axial_bar_static`（APDL SOLID185） |
| 报告生成、插图、误差表 | `report_build_exp1` |
| 源文件压缩包 | `package_fea_deliverables` |

## 实测结果（2026-12-16，v4.0.0 全局网格路径，L=100 b=15 h=8 F=800，E=200000，ν=0.3）

- 网格：849 节点 / 120 单元。
- 定向变形最大值：3.320227e-06 m（0.0033202 mm），理论 0.0033333 mm，误差 0.39%。
- 总变形最大值：3.321315e-06 m（0.0033213 mm）。
- 中部探针：法向应力 6666666.1 Pa（6.6667 MPa，误差 0.00%）；法向弹性应变 3.3333×10⁻⁵（误差 0.00%）。
- 对比：GUI 手工流程结果完全一致。

## 实测结果（2026-12-20，v4.1.0 面 Sizing 路径，L=120 b=12 h=6 F=800，E=200000，ν=0.3）

- 几何：实体位于 (2, 0, 2) 至 (122, 12, 8) mm，默认实体名；面 ID 5–10，固定面 6，加载面 8。
- 网格：`面尺寸调整` 作用于全部 6 个面，5 mm，1013 节点 / 144 单元；批量耗时 261.9 s。
- 定向变形最大值：6.649528e-06 m（0.0066495 mm），理论 0.0066667 mm，误差 0.26%。
- 总变形最大值：6.650468e-06 m（0.0066505 mm）。
- 中部探针：法向应力 11.1111 MPa（29 节点，误差 0.00%）；法向弹性应变 5.5556×10⁻⁵（误差 0.00%）；结果范围 9.0384–14.0869 MPa。
- 对比：与实验 1 报告的 800 N 手工 GUI 结果完全一致。

## 已知限制

- 仅支持 Windows + ANSYS 2021 R1 的固定安装路径；如路径不同请改 `ansys_common.py`。
- Workbench 版本/界面语言影响：脚本基于 21.1 的 Mechanical Python API；默认材料名称随语言本地化，但脚本不依赖材料名字符串。
- 不直接解析二进制 `.rst`；结果通过 Mechanical 求解器 API 与 APDL 输出读取（等价且更可靠）。
- `wb_run_axial_bar_experiment` 不导出云图 / 模型截图，报告所需图片需另行截取。
- `wb_run_axial_bar_experiment` 仅针对矩形杆轴向拉伸，其他载荷/约束请用 `wb_run_journal` 自定义日志脚本。
- 报告生成依赖模板中的标黄字段、占位文本（`______`、`【在此插入……】`）与锚点（`代入本组数据：`），目前适配实验 1 / 实验 2 模板；新模板需先保证上述结构，再可用 `report_list_answer_fields` 核对。
- `fea_rst_summary` 需要调用 ANSYS POST1 批处理读取 `.rst`，单次约 20 s（含许可证签出）。

## 版本记录

- **v4.2.0**（2026-12-25）：针对实验 2 问题加固。新增 `report_compliance`（标黄字段清单、严格模板合规校验）、`fea_exp2_report.report_build_exp2`（只写标黄项 + 4 行代入过程 + 几何说明作答 + 4 张截图 + 合规校验 + 总变形防呆）、`rst_reader.fea_rst_summary`（POST1 读取定向位移/应力/Z 向漂移/总变形）、`packaging.check_fea_submission`（命名/缺件/锁文件/wbpj 引用/他人学号审计）与 `package_fea_deliverables` 的 `.lock`/`journal2.wbjn` 过滤与 SHA-256 校验、`wb_audit_solution`（求解日志与零刚度方向审计）、`wb_run_journal` 打开前自动清理残留 `.lock`/`journal2.wbjn`；工具总数 17 → 23。
- **v4.1.0**（2026-12-20）：`wb_run_axial_bar_experiment` 改为与手工 GUI 同构的实现（草图起点 `origin_x/y/z`、默认实体名、无命名选择、六面 Sizing、几何面拾取约束与载荷），移除云图导出；仅保留面选择与载荷相关日志字段。
- **v4.0.0**（2026-12-16）：新增 Workbench 批处理自动化、`fea_axial_bar_static`、报告生成 / 去高亮、源文件打包，工具总数 10 → 17。
