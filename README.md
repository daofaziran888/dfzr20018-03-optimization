# 中药材种植溯源管理平台

种植户、质检员和采购商协作管理中药材从种源选育、田间管理、采收加工到流通溯源的全链条数据，确保每批药材可追溯至具体地块与农事操作。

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
| 种源管理 | `seed_source` | 种源档案 | 品种名称、种源产地、供应单位 |
| 地块台账 | `plot` | 种植地块 | 地块编号、面积亩数、土壤类型 |
| 农事记录 | `cultivation` | 农事台账 | 操作类型、操作日期、使用农资 |
| 农药施用 | `pesticide` | 施药记录 | 农药名称、稀释倍数、施用面积 |
| 施肥管理 | `fertilizer` | 施肥记录 | 肥料名称、施用量、施用方式 |
| 灌溉排涝 | `irrigation` | 灌溉记录 | 灌溉方式、用水量、灌溉时段 |
| 生长观测 | `growth` | 观测记录 | 观测日期、株高厘米、叶片数 |
| 采收记录 | `harvest` | 采收批次 | 采收日期、采收部位、鲜重公斤 |
| 产地加工 | `processing` | 加工记录 | 加工方法、加工日期、成品名称 |
| 质量检测 | `quality_test` | 检测报告 | 检测项目、检测标准、检测结果 |
| 仓储管理 | `warehouse` | 入库记录 | 批次编号、入库数量、仓储条件 |
| 溯源码 | `trace_code` | 溯源码 | 溯源码号、关联批次、生成日期 |
| 认证管理 | `certification` | 认证档案 | 认证类型、认证机构、发证日期 |
| 采购订单 | `purchase` | 订单 | 采购商、药材品种、订购数量 |
| 出库发运 | `shipment` | 发运单 | 发运批次、承运单位、发运日期 |
| 退货处理 | `return_order` | 退货单 | 退货原因、退货数量、申请日期 |
| 行情监测 | `price_trend` | 行情数据 | 药材品种、市场报价、报价日期 |
| 产量年报 | `annual_output` | 年报统计 | 统计年度、总产量公斤、平均亩产 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 溯源关联查询（检测报告 → 发运单）

核查员从一份检测报告出发筛选关联发运，入口在前端导航「溯源核查」（`/trace`，
`frontend/src/views/TraceQueryView.vue`），后端路径引擎在 `app/trace_paths.py`。

- `GET /api/trace/reports/{report_ref}/shipments?page=1&size=10`
  - `report_ref` 支持报告数字 id、登记编号（`QUAL-001`）或叙述短号（`Q1`）；
    也可用 `?report_id=1&report_no=QUAL-001` 同时核对所选报告与实际编号，不一致返回 400。
  - 沿 `_CROSS_REFS` 的实际关联编号图枚举全部简单路径（如
    `QUAL-001 → WARE-001 → SHIP-001` 仓储直连，以及
    `QUAL-001 → WARE-001 → PURC-001 → SHIP-001` 订单路径）。
  - **同一张发运单只占一个分页位置**（按发运单 id 去重后再分页，`total` 为去重数），
    每条路径完整保留在 `item.paths`（逐跳模块、字段、实际编号与 `path_key`），可逐条展开。
  - 同名品种、同名检测标准但来自别份报告的发运不会被误纳入，筛选只认真实关联编号。
  - 兼容入口：`/api/trace/report/...`、`/api/trace/quality_test/...`、
    `/api/quality_test/{report}/shipments`、`/api/trace/shipments?report=...`，
    以及通用列表的虚拟筛选 `GET /api/shipment?检测报告=QUAL-001`。
- 转交复核（出库发运已有动作中新增入口）：
  `POST /api/shipment/{id}/actions`，body `{"action":"转交复核",
  "context":{"report":"QUAL-001","path_key":"<path_key>"}}`；
  服务端在动作时重新核对当前有效路径，把待复核来源凭据（`待复核来源凭据`）
  连同当次采信的报告（`采信检测报告编号`）与路径快照（`采信路径`/`采信路径说明`）
  追加到原发运单的 `复核记录`。失去最后一条有效关联时返回 `ok:false`，不得转交。
  前端出库发运台账每行也有 `转交复核` 按钮（不带上下文时自动采信最短可用路径）。
- 撤回一条路径的末端关联：
  `POST /api/shipment/{id}/actions` body `{"action":"撤回关联",
  "context":{"report":"QUAL-001","path_key":"..."}}`
  （或 `POST /api/trace/reports/{r}/shipments/{s}/paths/{path_key}/withdraw`、
  `POST /api/trace/paths/withdraw`）。撤掉一条后其余路径仍可证明；
  最后一条撤完时原发运单 `核对状态=核对不通过`、来源凭据 `已失效`，不能再据该来源确认发运。
  带路径上下文的既有 `撤回记录` 动作也按此语义处理；不带上下文仍为原有的整单撤回。
- 既有 `GET /api/trace/{module}/{entry_id}` 保持原上下游字段不变，
  对检测报告额外返回 `report_shipments` 去重视图。
