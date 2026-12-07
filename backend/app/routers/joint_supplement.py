"""联合补查单接口：批量分派、现场领取、土样回填、改线与复核。

固定路径必须写在 /{order_id} 这类动态路径之前，避免被动态段抢先匹配。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query

from app.schemas import ActionResult
from app.services import joint_supplement as joint

router = APIRouter(prefix="/api/joint-supplement", tags=["联合补查"])


def _not_found(order_id: int) -> HTTPException:
    return HTTPException(status_code=404, detail=f"联合补查单 {order_id} 不存在")


def _result(
    outcome: tuple[dict[str, Any] | None, str],
) -> ActionResult:
    entry, message = outcome
    return ActionResult(ok=entry is not None, message=message, entry=entry)


def _values(payload: dict[str, Any]) -> dict[str, Any]:
    """允许 values 子对象或顶层字段；两种写法都能被服务读到。"""
    nested = payload.get("values")
    if isinstance(nested, dict):
        merged = dict(payload)
        merged.pop("values", None)
        merged.update(nested)
        return merged
    return payload


@router.get("", response_model=dict)
def list_orders(
    status: str | None = Query(default=None),
    route: str | None = Query(default=None),
) -> dict:
    """联合补查单列表；可按状态或路线筛选。"""
    items = joint.list_orders()
    if status:
        items = [item for item in items if item.get("status") == status]
    if route:
        items = [item for item in items if route in str(item.get("route", ""))]
    items = [joint.order_summary(item) for item in items]
    return {"items": items, "total": len(items)}


@router.get("/by-point", response_model=dict)
def by_point(point: str = Query(...)) -> dict:
    """按测点编号列出相关的补查单及该点两类作业的状态。"""
    items = joint.related_orders(point)
    return {"items": items, "total": len(items)}


@router.get("/related", response_model=dict)
def related(tree_code: str = Query(..., description="古树编号或测点编号")) -> dict:
    """按古树编号/测点查询关联的联合补查单。"""
    items = joint.related_orders(tree_code)
    return {"items": items, "total": len(items)}


@router.get("/actions", response_model=dict)
def list_actions() -> dict:
    """列出联合补查单可执行的动作及其前置状态。"""
    return joint.available_actions()


@router.get("/review", response_model=dict)
def review_list(route: str | None = Query(default=None)) -> dict:
    """树干测量复核列表：每张单的胸径/土壤完整度与土样到达情况。"""
    items = joint.review_list()
    if route:
        items = [item for item in items if route in str(item.get("路线", ""))]
    return {"items": items, "total": len(items)}


@router.get("/point-status", response_model=dict)
def point_status(
    point: str = Query(..., description="测点编号，如 B4"),
    type: str = Query("trunk", description="作业类型：trunk/soil"),
) -> dict:
    """跨线查询某测点某类作业当前由谁负责、是否还有未完成项。"""
    result = joint.point_status(type, point)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("message"))
    return result


@router.post("/dispatch/validate", response_model=ActionResult)
def validate_dispatch(payload: dict[str, Any] = Body(...)) -> ActionResult:
    """只做分派校验，不创建补查单。"""
    ok, message = joint.validate_dispatch(payload)
    return ActionResult(ok=ok, message=message)


@router.post("/dispatch", response_model=ActionResult)
def dispatch(payload: dict[str, Any] = Body(...)) -> ActionResult:
    """巡查员把一个路线的多个测点批量分派给胸径班组和土壤班组。"""
    entry, message = joint.dispatch(payload)
    if entry is None:
        return ActionResult(ok=False, message=message)
    return ActionResult(ok=True, message=message, entry=entry)


@router.get("/{order_id}/chain", response_model=dict)
def chain(order_id: int) -> dict:
    """查看某张补查单及其转线接续链。"""
    items = joint.chain(order_id)
    if not items:
        raise _not_found(order_id)
    return {"items": items, "total": len(items)}


@router.get("/{order_id}/review", response_model=dict)
def review(order_id: int) -> dict:
    """树干测量复核列表打开原补查单：核对土样是否到达、既有结果是否可查。"""
    entry, message = joint.review(order_id)
    if entry is None:
        raise _not_found(order_id)
    return entry


@router.post("/{order_id}/actions", response_model=ActionResult)
def run_action(
    order_id: int, payload: dict[str, Any] = Body(...)
) -> ActionResult:
    """在补查单上执行单测点动作；测点通过 values.测点 指定。"""
    action = str(payload.get("action") or "").strip()
    values = _values(payload)
    values.pop("action", None)
    if not action:
        return ActionResult(ok=False, message="必须写明动作")
    return _result(joint.apply_action(order_id, action, values))


@router.post("/{order_id}/change-route", response_model=ActionResult, include_in_schema=False)
def change_route_alias(order_id: int, payload: dict[str, Any] = Body(...)) -> ActionResult:
    return change_route(order_id, payload)


@router.post("/{order_id}/route-change", response_model=ActionResult)
def change_route(
    order_id: int, payload: dict[str, Any] = Body(...)
) -> ActionResult:
    """只把某个测点的某一类作业改到另一条线，并生成接续单。"""
    values = _values(payload)
    point = str(
        values.get("测点") or values.get("点位") or values.get("point") or ""
    ).strip()
    if not point:
        return ActionResult(ok=False, message="必须写明测点编号")
    return _result(joint.change_route(order_id, point, values))


@router.post("/{order_id}/continue", response_model=ActionResult)
def continue_point(
    order_id: int, payload: dict[str, Any] = Body(...)
) -> ActionResult:
    """在新单上接续跨线未完成项。"""
    return _result(joint.continue_point(order_id, _values(payload)))


@router.get("/{order_id}/trunk-review", response_model=dict, include_in_schema=False)
def trunk_review(order_id: int) -> dict:
    """树干测量复核视图的同义路径。"""
    return review(order_id)


@router.get("/{order_id}", response_model=dict)
def get_order(order_id: int) -> dict:
    """查看单张联合补查单的明细。"""
    entry = joint.get_order(order_id)
    if entry is None:
        raise _not_found(order_id)
    return entry
