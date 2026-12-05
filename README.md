# 文物修复保护档案系统

文物修复师、检测分析师和保护规划师共同管理可移动文物的检测评估、修复方案和预防性保护记录，核验修复效果后按年度汇总保护成果报告。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 文物登记 | `artifact_register` | 藏品档案 | 藏品编号、藏品名称、年代 |
| 病害评估 | `damage_assess` | 评估记录 | 关联藏品、病害类型、病害程度 |
| 材料分析 | `material_analysis` | 分析报告 | 分析样品、分析方法、成分结果 |
| 修复方案 | `restore_plan` | 方案文档 | 关联藏品、修复目标、修复工艺 |
| 修复实施 | `restore_process` | 实施记录 | 关联方案、操作步骤、使用材料 |
| 修复验收 | `restore_accept` | 验收记录 | 关联方案、验收项目、验收标准 |
| 环境监控 | `env_monitor` | 环境记录 | 监测区域、温度、湿度 |
| 虫霉防治 | `pest_control` | 防治记录 | 监测区域、虫害种类、霉变程度 |
| 展览筹划 | `exhibit_plan` | 展览项目 | 展览名称、展览主题、借展文物 |
| 外借管理 | `loan_out` | 借展档案 | 藏品编号、借用单位、借展项目 |
| 运输记录 | `transport_record` | 运输档案 | 运输任务、文物清单、运输方式 |
| 保险管理 | `insurance_policy` | 保单档案 | 关联文物、保险公司、保险金额 |
| 数字化项目 | `digitize_project` | 采集任务 | 关联藏品、采集方式、分辨率 |
| 技艺培训 | `skill_training` | 培训记录 | 培训主题、培训对象、培训讲师 |
| 学术成果 | `research_pub` | 研究成果 | 成果标题、研究领域、作者 |
| 年度报告 | `annual_report` | 保护年报 | 报告年份、保护项目、完成数量 |
| 设备校准 | `equipment_calib` | 计量档案 | 设备名称、设备型号、校准参数 |
| 标准管理 | `standard_reg` | 标准文献 | 标准编号、标准名称、发布机构 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 虫霉复查失败恢复（点位复检凭证）

虫霉防治记录处理完成进入「需复查」后，由 `app/services/recheck.py` 管理按点位签发的
复检凭证（采样委托，编号 `RC-xxxx`）和观察记录（编号 `OB-xxxx`），前端在「复查调度」页
（`/recheck`，`RecheckView.vue`）操作。

规则要点：

- **有效区间**：以处理日期为起点的本轮时间窗，观察须覆盖实查点位且落在窗内才有效；
  临柜「旧阴性」记录只留存备查，始终判无效，不能直接代替本轮复查。
- **出处可区分**：观察分「补测采样」（挂接本轮凭证的实际取证）和「旧阴性」（无凭证、
  仅留存）两类，原编号永久保留，已办结记录封存不得替换。
- **同柜同轮唯一**：同一柜体同一轮次同时只允许一张可执行采样委托。换组时新旧凭证一并
  冻结为「待交接」，期间都不能采样；恢复联网核对后旧凭证作废（须无实际采样），替换凭证
  才成为唯一可执行委托；旧凭证若已有实测则拒绝作废，须由原巡查组继续。
- **离线与交接**：巡查组可离线上报开始，凭证保留离线标记并按原编号留存取证；接替凭证经
  「接替自」字段与旧凭证形成可核对的交接链。
- **独立办结**：单个点位凭至少一条有效补测观察即可单独进入「复查办结」，不影响其他
  待复查点位；最终每个点位只保留一份有效复检。

接口（前缀 `/api/recheck`，固定路由在动态 `/api/{module}` 之前注册）：

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| GET | `/points` | 环境监控视角的点位凭证列表，标明谁能开始加测 |
| GET | `/points/{id}` | 单点位凭证与观察详情 |
| GET | `/points/{id}/reconcile` | 联网后核对旧/替换凭证各自的后续操作 |
| POST | `/points/{id}/vouchers` | 签发（领取）可执行采样凭证 |
| POST | `/points/{id}/vouchers/{vid}/offline-start` | 巡查组离线上报开始 |
| POST | `/points/{id}/handover` | 提交第二组接替请求（双方冻结） |
| POST | `/points/{id}/handover/confirm` | 联网核对：旧作废、替换生效 |
| POST | `/points/{id}/observations` | 登记观察（补测采样 / 旧阴性） |
| POST | `/points/{id}/close` | 满足条件的独立点位办结 |

领域测试：`backend/tests/test_recheck.py`（服务层，使用独立临时库，不依赖 HTTP）。

```bash
cd backend
.venv/bin/pip install pytest   # 仅测试需要
.venv/bin/python -m pytest tests/ -v
```
