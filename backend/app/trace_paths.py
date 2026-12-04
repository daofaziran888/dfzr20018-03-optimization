"""检测报告 → 出库发运的可证明路径引擎。

在 ``store._CROSS_REFS`` 描述的跨模块引用图上，从一份质量检测报告出发，
枚举到达发运单的**全部简单路径**：

- 同一张发运单可能由多条路径到达（例如 Q1→W1→S1 的仓储直连路径，
  以及 Q1→W1→O1→S1 的订单路径），聚合时按发运单去重，只占一个位置；
- 每条路径都保留完整的逐跳证据（哪个模块的哪个字段、引用了哪个实际编号），
  可以逐条展开核验；
- 路径是否有效只看当前数据里的关联编号是否仍然存在，因此撤掉某条关联后，
  对应路径立即消失，其余路径不受影响。

本模块只做只读图计算；任何写入（转交复核、撤回关联）都在
``app.services.shipment`` 中完成，符合“状态流转只允许在 services 里改”的约定。
"""
from __future__ import annotations

import hashlib
from typing import Any, Iterator

from app.store import _CROSS_REFS, store

# 任务叙述中使用的 Q1/W1/O1/S1 短编号到种子登记编号的兜底别名。
# 只有在按 id / 登记编号都解析不到时才使用；若数据里真的登记了 "Q1" 等编号，
# 精确匹配会优先命中。
NARRATIVE_ALIASES: dict[str, str] = {
    "Q1": "QUAL-001", "Q2": "QUAL-002", "Q3": "QUAL-003",
    "W1": "WARE-001", "W2": "WARE-002", "W3": "WARE-003",
    "O1": "PURC-001", "O2": "PURC-002", "O3": "PURC-003",
    "S1": "SHIP-001", "S2": "SHIP-002", "S3": "SHIP-003",
}

MODULE_LABELS: dict[str, str] = {
    "seed_source": "种源档案",
    "plot": "地块台账",
    "cultivation": "农事记录",
    "pesticide": "施药记录",
    "fertilizer": "施肥记录",
    "irrigation": "灌溉排涝",
    "growth": "生长观测",
    "harvest": "采收批次",
    "processing": "加工记录",
    "quality_test": "检测报告",
    "warehouse": "入库记录/仓储批次",
    "trace_code": "溯源码",
    "certification": "认证档案",
    "purchase": "采购订单",
    "shipment": "发运单",
    "return_order": "退货单",
    "price_trend": "行情数据",
    "annual_output": "产量年报",
}

REPORT_MODULE = "quality_test"
SHIPMENT_MODULE = "shipment"
MAX_PATHS = 100


class TraceRefError(ValueError):
    """筛选依据无法核对（报告不存在或 id/编号互相矛盾）。"""


def module_label(module: str) -> str:
    return MODULE_LABELS.get(module, module)


def entry_no(row: dict[str, Any] | None, module: str = "") -> str:
    if not row:
        return ""
    return str(row.get("登记编号") or row.get("批次编号") or row.get("发运批次") or row.get("id", ""))


def resolve_entry(module: str, ref: Any) -> dict[str, Any] | None:
    """按数字 id、登记编号（含叙述别名）解析一条模块记录。"""
    if ref is None:
        return None
    if isinstance(ref, int) and not isinstance(ref, bool):
        return store.find(module, ref)
    text = str(ref).strip()
    if not text:
        return None
    if text.isdigit():
        found = store.find(module, int(text))
        if found is not None:
            return found
    found = store.find_by_field(module, "登记编号", text)
    if found is not None:
        return found
    alias = NARRATIVE_ALIASES.get(text.upper())
    if alias and alias != text:
        found = store.find_by_field(module, "登记编号", alias)
        if found is not None:
            return found
    return None


def resolve_report(
    report_ref: Any = None,
    report_id: Any = None,
    report_no: Any = None,
) -> dict[str, Any]:
    """核对筛选请求所选报告：路径参数与查询参数里的 id/编号必须指向同一份报告。

    任何被显式提供却解析不到的报告依据（id 或编号）都视为筛选依据不成立，
    避免“选了 A 报告、实际按别的编号查询”的错配。
    """
    root: dict[str, Any] | None = None
    if report_ref is not None and str(report_ref).strip():
        root = resolve_entry(REPORT_MODULE, report_ref)
        if root is None:
            raise TraceRefError(f"所选检测报告 {report_ref} 不存在")
    if report_id not in (None, ""):
        by_id = resolve_entry(REPORT_MODULE, report_id)
        if by_id is None:
            raise TraceRefError(f"筛选依据中的检测报告 id={report_id} 不存在")
        if root is not None and int(root.get("id", -1)) != int(by_id.get("id", -2)):
            raise TraceRefError(
                f"筛选依据不一致：报告编号 {entry_no(root)} 与报告 id={report_id} 不是同一份检测报告"
            )
        root = root or by_id
    if report_no not in (None, "") and str(report_no).strip():
        raw_no = str(report_no).strip()
        by_no = store.find_by_field(REPORT_MODULE, "登记编号", raw_no)
        if by_no is None:
            # 允许传叙述别名（Q1 之类）
            by_no = resolve_entry(REPORT_MODULE, raw_no)
        if by_no is None:
            raise TraceRefError(f"筛选依据中的检测报告编号 {raw_no} 不存在")
        if root is not None and int(root.get("id", -1)) != int(by_no.get("id", -2)):
            raise TraceRefError(
                f"筛选依据不一致：所选报告 {entry_no(root)} 与实际编号 {entry_no(by_no)} 不是同一份检测报告"
            )
        root = root or by_no
    if root is None:
        raise TraceRefError("筛选请求缺少所选检测报告（report / report_id / report_no）")
    return root


def incoming_edges(module: str, row: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """枚举所有“通过某个关联字段指向当前节点”的边（沿业务链向下游方向）。"""
    target_no = entry_no(row, module)
    if not target_no:
        return
    for src_module, refs in _CROSS_REFS.items():
        for field, target_module in refs.items():
            if target_module != module:
                continue
            for src_row in store.rows(src_module):
                if str(src_row.get(field) or "").strip() == target_no:
                    yield {
                        "owner_module": src_module,
                        "field": field,
                        "owner": src_row,
                        "ref_value": target_no,
                    }


def _node_dto(module: str, row: dict[str, Any]) -> dict[str, Any]:
    return {
        "module": module,
        "module_label": module_label(module),
        "id": row.get("id"),
        "登记编号": entry_no(row, module),
        "status": row.get("status"),
        "data": row,
    }


def _path_key(signature: str) -> str:
    return "p-" + hashlib.sha1(signature.encode("utf-8")).hexdigest()[:10]


def _build_path(nodes: list[tuple[str, dict[str, Any]]], links: list[dict[str, Any]]) -> dict[str, Any]:
    """把 DFS 得到的节点链与边组装成可展开的路径 DTO。"""
    hops: list[dict[str, Any]] = []
    signature_parts: list[str] = []
    for i, link in enumerate(links):
        from_module, from_row = nodes[i]
        to_module, to_row = nodes[i + 1]
        owner = link["owner"]
        signature_parts.append(
            f"{link['owner_module']}:{owner.get('id')}:{link['field']}:{link['ref_value']}"
        )
        hops.append(
            {
                "seq": i + 1,
                "from": _node_dto(from_module, from_row),
                "to": _node_dto(to_module, to_row),
                "link": {
                    "owner_module": link["owner_module"],
                    "owner_module_label": module_label(link["owner_module"]),
                    "owner_id": owner.get("id"),
                    "field": link["field"],
                    "ref_value": link["ref_value"],
                },
                "description": (
                    f"{module_label(to_module)} {entry_no(to_row)} 通过「{link['field']}」"
                    f"关联{module_label(from_module)} {entry_no(from_row)}"
                ),
            }
        )
    signature = "|".join(signature_parts)
    root_module, root_row = nodes[0]
    target_module, target_row = nodes[-1]
    chain_text = " → ".join(
        f"{entry_no(row, mod)}" for mod, row in nodes
    )
    evidence_parts = [entry_no(nodes[0][1], nodes[0][0])]
    for i, link in enumerate(links):
        evidence_parts.append(
            f"（{link['field']}）→ {entry_no(nodes[i + 1][1], nodes[i + 1][0])}"
        )
    field_chain = "".join(evidence_parts)
    return {
        "path_key": _path_key(signature),
        "signature": signature,
        "hops": hops,
        "node_count": len(nodes),
        "hop_count": len(links),
        "root_module": root_module,
        "root_id": root_row.get("id"),
        "root_no": entry_no(root_row, root_module),
        "target_module": target_module,
        "target_id": target_row.get("id"),
        "target_no": entry_no(target_row, target_module),
        "description": chain_text,
        "evidence": field_chain,
    }


def enumerate_paths_for_root(
    root_module: str,
    root_row: dict[str, Any],
    target_module: str = SHIPMENT_MODULE,
    max_paths: int = MAX_PATHS,
) -> list[dict[str, Any]]:
    """枚举从指定根记录到目标模块的全部简单路径（按长度、key 稳定排序）。"""
    paths: list[dict[str, Any]] = []
    root_key = f"{root_module}:{root_row.get('id')}"

    def dfs(
        module: str,
        row: dict[str, Any],
        nodes: list[tuple[str, dict[str, Any]]],
        links: list[dict[str, Any]],
        seen: set[str],
    ) -> None:
        if len(paths) >= max_paths:
            return
        if module == target_module and len(nodes) >= 2:
            paths.append(_build_path(nodes, links))
            return
        for edge in incoming_edges(module, row):
            owner_module = edge["owner_module"]
            owner = edge["owner"]
            node_key = f"{owner_module}:{owner.get('id')}"
            if node_key in seen:
                continue
            seen.add(node_key)
            dfs(owner_module, owner, nodes + [(owner_module, owner)], links + [edge], seen)
            seen.discard(node_key)

    dfs(root_module, root_row, [(root_module, root_row)], [], {root_key})
    paths.sort(key=lambda p: (p["hop_count"], p["path_key"]))
    for index, path in enumerate(paths, start=1):
        path["path_index"] = index
        path["path_code"] = f"PATH-{index:02d}"
    return paths


def enumerate_report_shipment_paths(report_ref: Any) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """便捷入口：解析报告并枚举其到全部发运单的路径。"""
    root = resolve_entry(REPORT_MODULE, report_ref)
    if root is None:
        return None, []
    return root, enumerate_paths_for_root(REPORT_MODULE, root, SHIPMENT_MODULE)


def all_report_paths_for_shipment(shipment_row: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """找出任意检测报告到达该发运单的全部路径，返回 (报告, 路径) 列表。"""
    result: list[tuple[dict[str, Any], dict[str, Any]]] = []
    shipment_id = shipment_row.get("id")
    for report in store.rows(REPORT_MODULE):
        for path in enumerate_paths_for_root(REPORT_MODULE, report, SHIPMENT_MODULE):
            if int(path["target_id"] or -1) == int(shipment_id or -2):
                result.append((report, path))
    result.sort(key=lambda item: (item[1]["hop_count"], item[1]["path_key"]))
    return result


def match_path(
    paths: list[dict[str, Any]],
    *,
    path_key: str | None = None,
    link_field: str | None = None,
    path_index: int | str | None = None,
    signature: str | None = None,
) -> dict[str, Any] | None:
    """按 path_key / 序号 / 末跳关联字段 / 签名匹配一条当前仍成立的路径。"""
    if not paths:
        return None
    if path_key:
        key = str(path_key).strip()
        for p in paths:
            if p["path_key"] == key or p["path_code"] == key.upper():
                return p
        # 允许调用方传 PATH-1 / p1 / 1 这类序号
        digits = "".join(ch for ch in key if ch.isdigit())
        if digits:
            idx = int(digits)
            if 1 <= idx <= len(paths):
                return paths[idx - 1]
    if path_index not in (None, ""):
        try:
            idx = int(str(path_index).lstrip("pP") or "0")
            if 1 <= idx <= len(paths):
                return paths[idx - 1]
        except ValueError:
            pass
    if signature:
        for p in paths:
            if p["signature"] == signature:
                return p
    if link_field:
        field = str(link_field).strip()
        for p in paths:
            if p["hops"][-1]["link"]["field"] == field:
                return p
    return None


def compact_hops(path: dict[str, Any]) -> list[dict[str, Any]]:
    """把路径 hops 压成可持久化的纯数据快照（去掉内嵌 live 行，避免自引用）。"""
    compact_nodes = ("module", "module_label", "id", "登记编号", "status")
    return [
        {
            "seq": hop["seq"],
            "from": {key: hop["from"].get(key) for key in compact_nodes},
            "to": {key: hop["to"].get(key) for key in compact_nodes},
            "link": hop["link"],
            "description": hop["description"],
        }
        for hop in path["hops"]
    ]


def review_view(shipment: dict[str, Any], report_no: str | None = None) -> dict[str, Any] | None:
    """从发运单上的登记快照构造当前复核凭据视图。"""
    credential = shipment.get("待复核来源凭据") or shipment.get("来源凭据编号") or shipment.get("复核凭据号")
    if not credential:
        records = shipment.get("复核记录") or []
        if records:
            latest = records[-1]
            credential = latest.get("凭据编号")
            if report_no and latest.get("报告编号") and latest.get("报告编号") != report_no:
                return None
            return {
                "凭据编号": credential,
                "凭据状态": latest.get("凭据状态", "待复核"),
                "报告编号": latest.get("报告编号"),
                "报告id": latest.get("报告id"),
                "path_key": latest.get("path_key"),
                "路径说明": latest.get("路径说明"),
                "转交时间": latest.get("转交时间"),
                "核对状态": shipment.get("核对状态", latest.get("核对结果", "待复核")),
            }
        return None
    view = {
        "凭据编号": credential,
        "凭据状态": shipment.get("来源凭据状态", "待复核"),
        "报告编号": shipment.get("采信检测报告编号") or shipment.get("采信报告"),
        "报告id": shipment.get("采信检测报告id"),
        "path_key": shipment.get("采信路径key"),
        "路径说明": shipment.get("采信路径说明"),
        "转交时间": shipment.get("转交复核时间"),
        "核对状态": shipment.get("核对状态", "待复核"),
    }
    if report_no and view["报告编号"] and view["报告编号"] != report_no:
        return None
    return view


def shipment_trace_item(
    shipment: dict[str, Any],
    paths: list[dict[str, Any]],
    report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """组装去重后的发运单行：原始记录 + 路径集合 + 实时核对状态。"""
    item = dict(shipment)
    item["paths"] = paths
    item["path_count"] = len(paths)
    item["primary_path_key"] = paths[0]["path_key"] if paths else None
    report_no = entry_no(report, REPORT_MODULE) if report else None
    review = review_view(shipment, report_no)
    item["review"] = review
    if not paths:
        item["transferable"] = False
        item["verify_status"] = shipment.get("核对状态") or "核对不通过"
    else:
        item["transferable"] = True
        stored = shipment.get("核对状态")
        if stored:
            item["verify_status"] = stored
        elif review:
            item["verify_status"] = "待复核"
        else:
            item["verify_status"] = "可核对"
    return item


def report_shipment_items(report: dict[str, Any]) -> list[dict[str, Any]]:
    """返回一份报告去重后的全部发运单 DTO（已按发运单 id 稳定排序）。"""
    all_paths = enumerate_paths_for_root(REPORT_MODULE, report, SHIPMENT_MODULE)

    groups: dict[int, dict[str, Any]] = {}
    for path in all_paths:
        sid = int(path["target_id"])
        group = groups.setdefault(
            sid, {"shipment": store.find(SHIPMENT_MODULE, sid), "paths": []}
        )
        group["paths"].append(path)

    ordered = [groups[sid] for sid in sorted(groups)]
    return [
        shipment_trace_item(group["shipment"], group["paths"], report)
        for group in ordered
        if group["shipment"] is not None
    ]


def report_linked_numbers(report: dict[str, Any], items: list[dict[str, Any]]) -> list[dict[str, str]]:
    seen_numbers: set[tuple[str, str]] = set()
    linked: list[dict[str, str]] = []
    for item in items:
        for path in item.get("paths", []):
            for hop in path["hops"]:
                for side in ("from", "to"):
                    node = hop[side]
                    key = (node["module"], str(node["id"]))
                    if key not in seen_numbers:
                        seen_numbers.add(key)
                        linked.append({"module": node["module"], "编号": node["登记编号"]})
    return linked


def report_shipment_trace(
    report_ref: Any = None,
    *,
    page: int = 1,
    size: int = 20,
    report_id: Any = None,
    report_no: Any = None,
) -> dict[str, Any]:
    """检测报告筛选发运的主查询：先按发运单去重，再做稳定分页。

    返回统一的分页外壳 ``{items, total, page, size}``，并附带筛选依据
    （所选报告及其实际关联编号），保证翻页与同一次筛选的依据一致。
    """
    report = resolve_report(report_ref, report_id=report_id, report_no=report_no)
    items_all = report_shipment_items(report)
    total = len(items_all)
    page = max(1, int(page))
    size = min(200, max(1, int(size)))
    start = (page - 1) * size
    items = items_all[start:start + size]
    linked_numbers = report_linked_numbers(report, items_all)
    path_occurrences = sum(item["path_count"] for item in items_all)

    return {
        "report": _node_dto(REPORT_MODULE, report),
        "filter": {
            "basis": "quality_test → 实际跨模块关联编号图遍历",
            "selected_report_ref": str(report_ref) if report_ref is not None else report["登记编号"],
            "resolved_report_id": report.get("id"),
            "resolved_report_no": report.get("登记编号"),
            "report_checked": True,
            "linked_numbers": linked_numbers,
            "path_occurrences": path_occurrences,
            "dedup_shipment_total": total,
        },
        "items": items,
        "total": total,
        "page": page,
        "size": size,
        "total_pages": (total + size - 1) // size,
    }


def shipment_path_report(shipment_ref: Any) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """查看一张发运单当前可被哪些检测报告的哪些路径证明。"""
    shipment = resolve_entry(SHIPMENT_MODULE, shipment_ref)
    if shipment is None:
        return None, []
    collected = all_report_paths_for_shipment(shipment)
    result = [
        {
            "report": _node_dto(REPORT_MODULE, report),
            "path": path,
        }
        for report, path in collected
    ]
    return shipment, result
