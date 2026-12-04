"""出库发运领域服务：校验订单和仓储批次已确认后才允许发运。

在通用登记/状态动作之外，提供溯源核查工作流：

- ``转交复核``：从检测报告筛选结果中把一张发运单转交复核，
  把“待复核来源凭据”连同当次采信的报告与具体路径快照记到原发运单；
  动作执行时重新核对当前仍成立的关联路径，失去最后一条有效关联时拒绝转交；
- ``撤回关联``：撤回某一条可证明路径末端的关联编号（如发运单的
  ``关联仓储批次`` / ``关联订单``），路径立即消失；若该报告到发运单的
  全部路径都被撤完，原发运单显示“核对不通过”，原来源凭据失效。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store
from app.trace_paths import (
    TraceRefError,
    all_report_paths_for_shipment,
    compact_hops,
    match_path,
    report_shipment_items,
    resolve_report,
    enumerate_paths_for_root,
)

REVIEW_ACTION = "转交复核"
WITHDRAW_ACTION = "撤回关联"

# 列表接口可识别的“按检测报告溯源筛选”虚拟键。
REPORT_FILTER_KEYS = (
    "检测报告", "检测报告编号", "关联检测报告", "溯源报告",
    "report", "report_ref", "report_no", "report_id",
)


class ShipmentService(BaseModuleService):
    MODULE = "shipment"
    ENTITY = "发运单"
    OPERATION_TERM = "登记发运"
    LIST_FIELDS = ["发运批次", "承运单位", "发运日期", "收货地址", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["发运批次", "承运单位", "发运日期"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {
        "登记发运": "已确认",
        "提交确认": "待确认",
        "撤回记录": "已撤回",
        # 溯源核查动作不改变发运单自身的流转状态，只登记复核凭据与核对结论，
        # 因此不配置状态映射，由 _run_action 专门处理。
        REVIEW_ACTION: "待复核",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]
    ACTION_HOLD = None
    VIRTUAL_FILTER_FIELDS = list(REPORT_FILTER_KEYS)

    def _validate_entry(self, values: dict[str, Any]) -> list[str]:
        errors = []
        purchase_id = values.get("关联订单")
        if purchase_id:
            po = store.find_by_field("purchase", "登记编号", purchase_id)
            if po is None:
                errors.append(f"采购订单 {purchase_id} 不存在")
            elif po.get("status") != "已确认":
                errors.append(f"采购订单 {purchase_id} 状态为 {po.get('status')}，需先确认订单")
        warehouse_id = values.get("关联仓储批次")
        if warehouse_id:
            wh = store.find_by_field("warehouse", "登记编号", warehouse_id)
            if wh is None:
                errors.append(f"仓储批次 {warehouse_id} 不存在")
            elif wh.get("status") != "已确认":
                errors.append(f"仓储批次 {warehouse_id} 状态为 {wh.get('status')}，需先确认入库")
        return errors

    def _validate_action(self, entry: dict[str, Any], action: str) -> str | None:
        if action in ("登记发运", "提交确认"):
            purchase_id = entry.get("关联订单")
            if purchase_id:
                po = store.find_by_field("purchase", "登记编号", purchase_id)
                if po and po.get("status") != "已确认":
                    return f"采购订单 {purchase_id} 未确认，无法{action}"
        return None

    # ------------------------------------------------------------------
    # 按检测报告筛选发运（去重 + 分页在 trace_paths 引擎中完成）
    # ------------------------------------------------------------------
    def _extract_report_ref(self, virtual: dict[str, str]) -> tuple[Any, Any, Any]:
        report_ref = None
        for key in ("report", "report_ref", "检测报告", "检测报告编号", "关联检测报告", "溯源报告"):
            if virtual.get(key):
                report_ref = virtual[key]
                break
        report_id = virtual.get("report_id")
        report_no = virtual.get("report_no")
        if not report_no:
            for key in ("report_no", "检测报告编号"):
                if virtual.get(key) and key != "检测报告":
                    report_no = virtual[key]
                    break
        return report_ref, report_id, report_no

    def _list_with_virtual_filters(
        self, *, virtual: dict[str, str], keyword: str | None, status: str | None,
        page: int, size: int,
    ) -> tuple[list[dict[str, Any]], int]:
        report_ref, report_id, report_no = self._extract_report_ref(virtual)
        try:
            report = resolve_report(report_ref, report_id=report_id, report_no=report_no)
        except TraceRefError as exc:
            # 筛选依据不成立时返回空结果而不是 500；路由层也可直接调用专用查询拿到 400。
            return [], 0
        items = report_shipment_items(report)
        if status:
            items = [row for row in items if row.get("status") == status]
        if keyword and self.LIST_FIELDS:
            field = self.LIST_FIELDS[0]
            needle = keyword.casefold()
            items = [row for row in items if needle in str(row.get(field, "")).casefold()]
        total = len(items)
        start = (page - 1) * size
        return items[start:start + size], total

    # ------------------------------------------------------------------
    # 动作分派
    # ------------------------------------------------------------------
    def _run_action(
        self,
        entry_id: int,
        action: str,
        context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        context = context or {}
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action == REVIEW_ACTION:
            return self.transfer_for_review(entry, context)
        if action == WITHDRAW_ACTION:
            return self.withdraw_path(entry, context)
        # 兼容写法：通过既有“撤回记录”动作携带路径定位上下文时，
        # 语义是撤回某条溯源关联（而不是把整张发运单置为已撤回）。
        if action == "撤回记录" and (
            context.get("path_key") or context.get("link_field")
            or context.get("path_index") or context.get("signature")
        ):
            return self.withdraw_path(entry, context)
        return super()._run_action(entry_id, action, context)

    # ------------------------------------------------------------------
    # 转交复核：登记待复核来源凭据 + 当次采信的报告与路径
    # ------------------------------------------------------------------
    def _context_report(self, context: dict[str, Any]) -> Any:
        return (
            context.get("report")
            or context.get("report_ref")
            or context.get("report_no")
            or context.get("report_id")
        )

    def _paths_for_context(
        self, entry: dict[str, Any], context: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        """返回 (采信报告, 该报告到本发运单的当前有效路径)；无报告上下文时跨报告寻找。"""
        report_ref = self._context_report(context)
        if report_ref not in (None, ""):
            report = resolve_report(report_ref, report_id=context.get("report_id"),
                                    report_no=context.get("report_no"))
            paths = [
                p for p in enumerate_paths_for_root("quality_test", report, self.MODULE)
                if int(p["target_id"] or -1) == int(entry.get("id", -2))
            ]
            return report, paths
        collected = all_report_paths_for_shipment(entry)
        if collected:
            report, path = collected[0]
            return report, [p for _, p in collected]
        return None, []

    def transfer_for_review(
        self, entry: dict[str, Any], context: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        try:
            report, paths = self._paths_for_context(entry, context)
        except TraceRefError as exc:
            return None, str(exc)
        if report is None or not paths:
            return None, (
                f"发运单 {entry.get('登记编号') or entry.get('id')} 已失去最后一条有效关联路径，"
                "不能再转交为有效来源"
            )

        chosen = match_path(
            paths,
            path_key=context.get("path_key") or context.get("pathKey"),
            link_field=context.get("link_field"),
            path_index=context.get("path_index"),
            signature=context.get("signature"),
        ) or paths[0]

        history = entry.setdefault("复核记录", [])
        seq = len(history) + 1
        credential = str(context.get("credential") or "").strip() or (
            f"RV-{int(entry.get('id', 0)):03d}-{seq:02d}"
        )
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        report_no = str(report.get("登记编号") or "")
        snapshot = {
            "凭据编号": credential,
            "凭据状态": "待复核",
            "核对状态": "待复核",
            "报告id": report.get("id"),
            "报告编号": report_no,
            "报告名称": report.get("检测项目") or report.get("检测标准") or "",
            "path_key": chosen["path_key"],
            "path_code": chosen.get("path_code"),
            "signature": chosen["signature"],
            "路径说明": chosen["description"],
            "证据链": chosen["evidence"],
            "路径": compact_hops(chosen),
            "转交时间": now,
            "转交备注": str(context.get("remark") or ""),
            "采信方式": "核查员从检测报告筛选发运后采信",
        }
        history.append(snapshot)

        # 同一组“待复核来源凭据”在发运单上的多别名落库，保证列表/详情都能读到。
        entry.update({
            "核对状态": "待复核",
            "复核状态": "待复核",
            "来源核对状态": "待复核",
            "待复核来源凭据": credential,
            "来源凭据": credential,
            "来源凭据编号": credential,
            "复核凭据号": credential,
            "凭据编号": credential,
            "来源凭据状态": "待复核",
            "采信检测报告": report_no,
            "采信检测报告编号": report_no,
            "采信报告": report_no,
            "采信报告id": report.get("id"),
            "采信检测报告id": report.get("id"),
            "采信路径key": chosen["path_key"],
            "采信路径编码": chosen.get("path_code"),
            "采信路径说明": chosen["description"],
            "采信路径证据": chosen["evidence"],
            "采信路径": compact_hops(chosen),
            "转交复核时间": now,
        })
        message = (
            f"发运单 {entry.get('登记编号')} 已转交复核：待复核来源凭据 {credential}，"
            f"当次采信检测报告 {report_no} 与路径「{chosen['description']}」已记到原发运单"
        )
        return entry, message

    # ------------------------------------------------------------------
    # 撤回一条路径的末端关联；其余路径仍可证明本发运单
    # ------------------------------------------------------------------
    def withdraw_path(
        self, entry: dict[str, Any], context: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        report_ref = self._context_report(context)
        scoped_report: dict[str, Any] | None = None
        candidates: list[tuple[dict[str, Any], dict[str, Any]]] = []
        try:
            if report_ref not in (None, ""):
                scoped_report = resolve_report(
                    report_ref, report_id=context.get("report_id"),
                    report_no=context.get("report_no"))
                for path in enumerate_paths_for_root("quality_test", scoped_report, self.MODULE):
                    if int(path["target_id"] or -1) == int(entry.get("id", -2)):
                        candidates.append((scoped_report, path))
            else:
                candidates = all_report_paths_for_shipment(entry)
        except TraceRefError as exc:
            return None, str(exc)

        if not candidates:
            return None, (
                f"发运单 {entry.get('登记编号')} 当前没有可撤回的溯源路径"
                "（关联可能已被撤完）"
            )

        paths_only = [path for _, path in candidates]
        chosen = match_path(
            paths_only,
            path_key=context.get("path_key") or context.get("pathKey"),
            link_field=context.get("link_field"),
            path_index=context.get("path_index"),
            signature=context.get("signature"),
        )
        if chosen is None:
            selector = context.get("path_key") or context.get("link_field") or context.get("path_index")
            if selector is not None and str(selector).strip():
                return None, f"指定路径 {selector} 当前已不存在，无法重复撤回"
            if len(candidates) == 1:
                chosen = paths_only[0]
            else:
                return None, "存在多条有效路径，请指定要撤回的 path_key 或关联字段"

        root_report = next(
            (report for report, path in candidates if path["path_key"] == chosen["path_key"]),
            scoped_report or candidates[0][0],
        )
        last_hop = chosen["hops"][-1]
        link = last_hop["link"]
        field = link["field"]
        old_value = entry.get(field)
        if link.get("owner_module") != self.MODULE or int(link.get("owner_id") or -1) != int(entry.get("id", -2)):
            return None, "路径末端关联不属于本发运单，拒绝撤回"
        if old_value is None or str(old_value).strip() == "":
            return None, f"发运单的关联字段「{field}」原本就没有编号，路径已不可用"

        # 撤掉这条路径独有的末端关联（发运单自身的引用字段），不影响另一条路径。
        entry[field] = None
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        audit = {
            "撤回时间": now,
            "path_key": chosen["path_key"],
            "路径说明": chosen["description"],
            "撤回关联": {"module": self.MODULE, "field": field, "原编号": old_value},
            "采信报告编号": root_report.get("登记编号"),
            "操作备注": str(context.get("remark") or ""),
        }
        entry.setdefault("路径撤回记录", []).append(audit)
        entry["最近路径撤回"] = (
            f"{now} 撤回「{field}={old_value}」对应路径：{chosen['description']}"
        )

        # 实时重算同一报告依据下的剩余路径。
        remaining = [
            path for path in enumerate_paths_for_root("quality_test", root_report, self.MODULE)
            if int(path["target_id"] or -1) == int(entry.get("id", -2))
        ]
        entry["当前有效路径数"] = len(remaining)
        credential = entry.get("待复核来源凭据") or entry.get("来源凭据编号")

        if not remaining:
            entry.update({
                "核对状态": "核对不通过",
                "复核状态": "核对不通过",
                "来源核对状态": "核对不通过",
                "来源凭据状态": "已失效",
                "凭据核对结果": "核对不通过",
            })
            records = entry.get("复核记录") or []
            if records:
                records[-1].update({"凭据状态": "已失效", "核对结果": "核对不通过"})
            message = (
                f"已撤回发运单 {entry.get('登记编号')} 的最后一条路径「{chosen['description']}」；"
                "该检测报告已无有效关联指向本发运单，原发运单显示核对不通过，"
                "不能再据这份来源凭据确认发运"
            )
        else:
            if credential:
                entry.update({"核对状态": "待复核", "来源凭据状态": "待复核"})
                records = entry.get("复核记录") or []
                if records and records[-1].get("path_key") == chosen["path_key"]:
                    records[-1]["采信路径状态"] = "已撤回"
            remaining_text = "；".join(p["description"] for p in remaining)
            message = (
                f"已撤回路径「{chosen['description']}」，发运单 {entry.get('登记编号')} "
                f"仍有 {len(remaining)} 条可证明路径可继续核查：{remaining_text}"
            )
        return entry, message
