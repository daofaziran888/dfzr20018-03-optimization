"""溯源关联查询路由：检测报告 → 发运单的去重路径、分页与复核/撤回动作。

主查询：
    GET /api/trace/reports/{report_ref}/shipments?page=&size=
同一发运单经多条路径到达时只返回一个位置（items 按发运单去重），
每条可证明路径放在 item.paths 中可展开。

动作复用 shipment 领域服务的“转交复核 / 撤回关联”，
与通用动作接口 POST /api/shipment/{id}/actions 走同一套业务逻辑。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.schemas import ActionResult, TraceReviewPayload, TraceWithdrawPayload
from app.services import service_for
from app.store import store
from app.trace_paths import (
    TraceRefError,
    report_shipment_trace,
    resolve_entry,
    shipment_path_report,
)

router = APIRouter(prefix="/api/trace", tags=["溯源关联查询"])


def _shipment_service():
    service = service_for("shipment")
    if service is None:  # pragma: no cover - 注册表固定包含 shipment
        raise HTTPException(status_code=404, detail="未知业务模块：shipment")
    return service


def _resolve_shipment_or_404(shipment_ref: Any) -> dict[str, Any]:
    shipment = resolve_entry("shipment", shipment_ref)
    if shipment is None:
        raise HTTPException(status_code=404, detail=f"发运单 {shipment_ref} 不存在")
    return shipment


def _trace_query(report_ref: Any, page: int, size: int,
                 report_id: Any, report_no: Any) -> dict[str, Any]:
    try:
        return report_shipment_trace(
            report_ref, page=page, size=size,
            report_id=report_id, report_no=report_no,
        )
    except TraceRefError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _review_context(report_ref: Any, payload: TraceReviewPayload | None) -> dict[str, Any]:
    context: dict[str, Any] = {}
    if payload is not None:
        context.update(payload.context or {})
        for key in ("path_key", "link_field", "path_index", "signature",
                    "credential", "remark"):
            value = getattr(payload, key, None)
            if value is not None and value != "":
                context.setdefault(key, value)
    if report_ref not in (None, ""):
        context.setdefault("report", report_ref)
    return context


def _withdraw_context(report_ref: Any, payload: TraceWithdrawPayload) -> dict[str, Any]:
    context = _review_context(report_ref, payload)
    for key in ("report", "report_ref", "report_id", "report_no"):
        value = getattr(payload, key, None)
        if value is not None and value != "":
            context[key] = value
    if report_ref not in (None, "") and not context.get("report"):
        context["report"] = report_ref
    return context


@router.get("/reports/{report_ref}/shipments")
def report_shipments(
    report_ref: str,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
    report_id: int | None = Query(default=None),
    report_no: str | None = Query(default=None),
) -> dict[str, Any]:
    """从一份检测报告筛选关联发运：去重分页，附带每条可证明路径。"""
    return _trace_query(report_ref, page, size, report_id, report_no)


@router.get("/report/{report_ref}/shipments")
def report_shipments_singular(
    report_ref: str,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
    report_id: int | None = Query(default=None),
    report_no: str | None = Query(default=None),
) -> dict[str, Any]:
    """``/reports/`` 的单数别名。"""
    return _trace_query(report_ref, page, size, report_id, report_no)


@router.get("/quality_test/{report_ref}/shipments")
def quality_test_report_shipments(
    report_ref: str,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> dict[str, Any]:
    """带模块名的别名：/api/trace/quality_test/QUAL-001/shipments。"""
    return _trace_query(report_ref, page, size, None, None)


@router.get("/shipments")
def trace_shipments(
    report: str | None = Query(default=None),
    report_ref: str | None = Query(default=None),
    report_id: int | None = Query(default=None),
    report_no: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> dict[str, Any]:
    """查询参数形式：GET /api/trace/shipments?report=QUAL-001&page=1&size=2。"""
    ref = report or report_ref
    if not ref and report_id is None and not report_no:
        raise HTTPException(status_code=400, detail="缺少筛选依据：请提供 report / report_id / report_no")
    return _trace_query(ref, page, size, report_id, report_no)


@router.get("/shipments/{shipment_ref}/paths")
def shipment_paths(shipment_ref: str) -> dict[str, Any]:
    """查看一张发运单当前可被哪些检测报告、哪些路径证明。"""
    shipment, paths = shipment_path_report(shipment_ref)
    if shipment is None:
        raise HTTPException(status_code=404, detail=f"发运单 {shipment_ref} 不存在")
    return {
        "shipment": shipment,
        "items": paths,
        "count": len(paths),
    }


@router.post("/reports/{report_ref}/shipments/{shipment_ref}/review", response_model=ActionResult)
def transfer_report_shipment_review(
    report_ref: str,
    shipment_ref: str,
    payload: TraceReviewPayload | None = None,
) -> ActionResult:
    """核查员采信某条路径，把发运单转交复核（凭据+报告+路径记到原发运单）。"""
    shipment = _resolve_shipment_or_404(shipment_ref)
    context = _review_context(report_ref, payload)
    entry, message = _shipment_service().run_action(
        int(shipment["id"]), "转交复核", context=context)
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post("/shipments/{shipment_ref}/review", response_model=ActionResult)
def transfer_shipment_review(
    shipment_ref: str,
    payload: TraceWithdrawPayload,
) -> ActionResult:
    """不带报告路径参数的转交复核；报告与路径在请求体中给出。"""
    shipment = _resolve_shipment_or_404(shipment_ref)
    context = _withdraw_context(None, payload)
    entry, message = _shipment_service().run_action(
        int(shipment["id"]), "转交复核", context=context)
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post(
    "/reports/{report_ref}/shipments/{shipment_ref}/paths/{path_key}/withdraw",
    response_model=ActionResult,
)
def withdraw_report_path(
    report_ref: str,
    shipment_ref: str,
    path_key: str,
    payload: TraceReviewPayload | None = None,
) -> ActionResult:
    """撤回指定路径末端的关联；撤完最后一条后发运单核对不通过。"""
    shipment = _resolve_shipment_or_404(shipment_ref)
    context = _review_context(report_ref, payload)
    context["path_key"] = path_key
    entry, message = _shipment_service().run_action(
        int(shipment["id"]), "撤回关联", context=context)
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post("/paths/withdraw", response_model=ActionResult)
def withdraw_path(payload: TraceWithdrawPayload) -> ActionResult:
    """通用撤回入口：请求体给出 report / shipment / path_key（或 link_field）。"""
    if not payload.report and not payload.report_ref and not payload.report_id and not payload.report_no:
        raise HTTPException(status_code=400, detail="撤回路径必须指定筛选报告 report")
    shipment_ref = payload.shipment or payload.shipment_ref or payload.context.get("shipment") \
        or payload.context.get("shipment_ref")
    if not shipment_ref:
        raise HTTPException(status_code=400, detail="撤回路径必须指定发运单 shipment")
    shipment = _resolve_shipment_or_404(shipment_ref)
    context = _withdraw_context(None, payload)
    entry, message = _shipment_service().run_action(
        int(shipment["id"]), "撤回关联", context=context)
    return ActionResult(ok=entry is not None, message=message, entry=entry)
