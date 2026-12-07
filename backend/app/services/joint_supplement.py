"""联合补查领域服务：巡查员按路线批量登记测点，把胸径复核与土壤采样分派给两组班组。

一次分派把同一批测点拆成两类独立明细：
- 胸径测点（trunk_points）：记录胸径CM，由树干测量负责；
- 土壤采样点（soil_points）：记录补采位置，由土壤检测签收、回填并上传土样。

每个测点的每一类现场作业最多只能有一个当前负责班组。改线只搬走被点名的那一类
作业并单独生成接续单，另一类作业和既有结果原样保留；已验收的测量不会被重置。
"""
from __future__ import annotations

from typing import Any

from app.store import store

MODULE = "joint_supplement"
ENTITY = "联合补查单"
DOCUMENT = "joint_supplement"

ROUTES = ("北线", "南线")

TRUNK_DONE = {"已完成", "已采用"}
SOIL_DONE = {"已完成"}
WITHDRAWN = {"已退回", "已转线"}

TYPE_LABEL = {"trunk": "胸径复核", "soil": "土壤采样"}

# 动作 -> (作业类型, 允许的前置状态, 目标状态)。动作只作用于点名的测点。
ACTION_RULES: dict[str, tuple[str, set[str], str]] = {
    "领取胸径复核": ("trunk", {"待领取", "待接续"}, "已接单"),
    "提交胸径实测": ("trunk", {"已接单"}, "已完成"),
    "采用原胸径": ("trunk", {"已完成"}, "已采用"),
    "退回胸径复核": ("trunk", {"待领取", "已接单", "已完成"}, "已退回"),
    "领取土壤采样": ("soil", {"待领取", "待接续"}, "已接单"),
    "签收并回填土样": ("soil", {"已接单"}, "已回填"),
    "上传土样": ("soil", {"已回填", "上传失败"}, "已完成"),
    "标记上传失败": ("soil", {"已回填", "上传失败"}, "上传失败"),
    "补传土样": ("soil", {"上传失败"}, "已完成"),
    "退回土壤采样": ("soil", {"待领取", "已接单", "已回填", "上传失败"}, "已退回"),
    "重新采集土样": ("soil", {"已回填"}, "已接单"),
}

# 常见叫法归一，避免前端或调用方用近义动作名时落到“不属于可执行范围”。
ACTION_ALIASES = {
    "验收胸径": "验收胸径复核",
    "验收土壤": "验收土壤采样",
    "采用本点原胸径": "采用本点胸径",
    "采用本点土样结果": "采用本点土样",

    "领取": "领取胸径复核",
    "接单": "领取胸径复核",
    "接单登记": "领取胸径复核",
    "提交接单": "领取胸径复核",
    "提交结果": "提交胸径实测",
    "提交测量": "提交胸径实测",
    "提交胸径复核": "提交胸径实测",
    "submit": "提交胸径实测",
    "claim": "领取胸径复核",
    "return": "退回胸径复核",
    "reject": "退回胸径复核",
    "accept": "验收补查单",
    "backfill": "签收并回填土样",
    "sign_and_backfill": "签收并回填土样",
    "receive_sample": "签收并回填土样",
    "upload_sample": "上传土样",
    "resend": "补传土样",
    "reupload": "补传土样",
    "mark_failed": "标记上传失败",
    "withdraw": "退回胸径复核",
    "exit": "退回胸径复核",
    "resample": "重新采集土样",
    "adopt": "采用原胸径",
    "group_claim": "整组领办",
    "领取胸径": "领取胸径复核",
    "领取测量": "领取胸径复核",
    "接单胸径复核": "领取胸径复核",
    "提交胸径": "提交胸径实测",
    "回填胸径": "提交胸径实测",
    "提交实测": "提交胸径实测",
    "采用胸径": "采用原胸径",
    "确认原胸径": "采用原胸径",
    "退回胸径": "退回胸径复核",
    "退出胸径复核": "退回胸径复核",
    "领取采样": "领取土壤采样",
    "领取土壤": "领取土壤采样",
    "接单土壤采样": "领取土壤采样",
    "签收土样": "签收并回填土样",
    "签收并回填": "签收并回填土样",
    "回填土样": "签收并回填土样",
    "上传采样": "上传土样",
    "上传": "上传土样",
    "标记上传异常": "标记上传失败",
    "上传失败": "标记上传失败",
    "补传": "补传土样",
    "重传土样": "补传土样",
    "退回采样": "退回土壤采样",
    "整组领取": "整组领办",
    "整体领办": "整组领办",
    "领办": "整组领办",
    "验收": "验收补查单",
    "验收单": "验收补查单",
    "重新采样": "重新采集土样",
    "重采土样": "重新采集土样",
    "按新采样点重采": "重新采集土样",
    "退回土壤": "退回土壤采样",
    "退出土壤采样": "退回土壤采样",
}

ORDER_ACTIONS = {
    "整组领办": "group",
    "验收补查单": "accept_all",
    "验收胸径复核": "accept_trunk",
    "验收土壤采样": "accept_soil",
    "采用本点胸径": "accept_point_trunk",
    "采用本点土样": "accept_point_soil",
}


# ---------------------------------------------------------------------------
# 输入兼容：前端、测试脚本和外部调用常用不同字段名，统一收敛到这里。
# ---------------------------------------------------------------------------

def _first(values: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in values and values[key] not in (None, ""):
            return values[key]
    return None


def _read_point_code(values: dict[str, Any]) -> str:
    return str(
        _first(values, "测点", "点位", "point", "points", "点号") or ""
    ).strip()


def _read_type(values: dict[str, Any]) -> str | None:
    raw = _first(
        values,
        "作业类型",
        "类型",
        "type",
        "point_type",
        "work_type",
        "作业",
    )
    return _normalize_type(raw)


def _read_team(values: dict[str, Any]) -> str:
    return str(
        _first(values, "班组", "队伍", "team", "group", "handler", "作业班组") or ""
    ).strip()


def _read_route(values: dict[str, Any]) -> str:
    raw = str(
        _first(values, "路线", "route", "target_route", "to_route", "新路线") or ""
    ).strip()
    return {"north": "北线", "south": "南线", "N": "北线", "S": "南线"}.get(
        raw, raw
    )


def _same_team(left: str | None, right: str | None) -> bool:
    """班组名允许带/不带路线前缀（北线测量组 vs 测量组），否则现场很容易被卡住。"""
    def core(name: str | None) -> str:
        text = str(name or "").strip()
        for prefix in ROUTES:
            if text.startswith(prefix):
                text = text[len(prefix):]
        return text

    return bool(left) and bool(right) and core(left) == core(right)


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------

def _new_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def _point_text(points: list[dict[str, Any]]) -> str:
    """只列出仍然有效的测点：已转线/已退回的点不再算在本单的路线上。"""
    live = [str(p["point"]) for p in points if p["status"] not in WITHDRAWN]
    return "、".join(live) or "—"


def _reject(message: str) -> tuple[None, str]:
    return None, message


def _point_list(order: dict[str, Any], point_type: str) -> list[dict[str, Any]]:
    return order["trunk_points"] if point_type == "trunk" else order["soil_points"]


def _point(order: dict[str, Any], point_type: str, code: str) -> dict[str, Any] | None:
    return next((p for p in _point_list(order, point_type) if p["point"] == code), None)


def _normalize_type(value: Any) -> str | None:
    text = str(value or "").strip()
    if text in ("trunk", "胸径", "胸径复核", "测量"):
        return "trunk"
    if text in ("soil", "土壤", "土壤采样", "采样"):
        return "soil"
    return None


def _canonical_action(action: str) -> str:
    return ACTION_ALIASES.get(str(action or "").strip(), str(action or "").strip())


def _refresh(order: dict[str, Any]) -> None:
    """派生整张单的汇总状态；不改变任何测点的作业明细。"""
    trunk = order["trunk_points"]
    soil = order["soil_points"]
    active_trunk = [p for p in trunk if p["status"] not in WITHDRAWN]
    active_soil = [p for p in soil if p["status"] not in WITHDRAWN]
    # 全部测点都退出时不能算“已完成”，否则会把整单误判成已验收。
    order["trunk_complete"] = bool(active_trunk) and all(
        p["status"] in TRUNK_DONE for p in active_trunk
    )
    order["soil_complete"] = bool(active_soil) and all(
        p["status"] in SOIL_DONE for p in active_soil
    )
    total = trunk + soil
    if not total:
        order["status"] = "已分派"
        order["pending"] = True
        return
    if trunk and soil:
        complete = order["trunk_complete"] and order["soil_complete"]
    elif trunk:
        complete = order["trunk_complete"]
    elif soil:
        complete = order["soil_complete"]
    else:
        complete = False
    if complete:
        order["status"] = "已验收"
        order["pending"] = False
        return
    if all(p["status"] in WITHDRAWN for p in total):
        order["status"] = "已清退"
        order["pending"] = False
        return
    # 有作业正在现场处理、或已经提交了部分结果时才是“执行中”；仍全是
    # 待领取/待接续的单子保留“已分派/待接续”。
    has_progress = any(
        p["status"] in ("已接单", "已完成", "已采用", "已回填", "上传失败")
        for p in total
        if p["status"] not in WITHDRAWN
    )
    if has_progress:
        order["status"] = "执行中"
    elif order["status"] not in ("已分派", "待接续"):
        order["status"] = "已分派"
    order["pending"] = True


def _derive_text(order: dict[str, Any]) -> None:
    order["trunk_point_text"] = _point_text(order["trunk_points"])
    order["soil_point_text"] = _point_text(order["soil_points"])
    # 原单的路线保持不变；被移走的作业各自记在自己的明细里，这里只汇总仍在
    # 本单上的有效作业涉及哪些路线，避免把整张单误读成“已经改线”。
    active = [
        p for p in order["trunk_points"] + order["soil_points"]
        if p["status"] not in WITHDRAWN
    ]
    order["active_routes"] = sorted(
        dict.fromkeys(str(p.get("route")) for p in active)
    )


def _append_history(order: dict[str, Any], text: str) -> None:
    order.setdefault("history", []).append(text)


def _sample_position(values: dict[str, Any], code: str, route: str) -> str:
    positions = values.get("补采位置")
    if isinstance(positions, dict):
        chosen = str(positions.get(code) or "").strip()
        if chosen:
            return chosen
    text = str(positions or "").strip()
    return text or f"{route} {code} 根区"


# ---------------------------------------------------------------------------
# 分派
# ---------------------------------------------------------------------------

def validate_dispatch(values: dict[str, Any]) -> tuple[bool, str]:
    """只校验分派内容，不落库：前端可先给巡查员看冲突提示。"""
    route = _read_route(values)
    if route not in ROUTES:
        return False, "分派必须写明路线（北线/南线）"
    trunk_team = str(
        _first(values, "胸径班组", "trunk_team", "测量班组", "测量组") or ""
    ).strip()
    soil_team = str(
        _first(values, "土壤班组", "soil_team", "采样班组", "土壤组") or ""
    ).strip()
    if not trunk_team or not soil_team:
        return False, "分派必须分别写明胸径班组和土壤班组"
    raw_points = _first(values, "测点", "点位", "points", "测点列表") or []
    if isinstance(raw_points, str):
        raw_points = [part.strip() for part in raw_points.replace("，", ",").split(",") if part.strip()]
    if not isinstance(raw_points, list) or not raw_points:
        return False, "分派必须至少选择一个测点"
    codes = [
        str(item.get("点位") if isinstance(item, dict) else item).strip()
        for item in raw_points
    ]
    if any(not code for code in codes):
        return False, "测点编号不能为空"
    detail: dict[tuple[str, str], list[str]] = {}
    for order in store.documents(DOCUMENT):
        for point_type, points in (
            (TYPE_LABEL["trunk"], order["trunk_points"]),
            (TYPE_LABEL["soil"], order["soil_points"]),
        ):
            for point in points:
                if point["point"] in codes and point["status"] not in WITHDRAWN:
                    key = (order["单号"], point["point"])
                    detail.setdefault(key, []).append(
                        f"{point_type}（{point['status']}）"
                    )
    if detail:
        text = "；".join(
            f"{order_no} 的 {code}：{'、'.join(parts)}"
            for (order_no, code), parts in detail.items()
        )
        return False, f"以下测点还有未完成作业，不能重复分派：{text}"
    return True, f"可以分派 {len(set(codes))} 个测点到 {trunk_team} / {soil_team}"


def dispatch(values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """巡查员把一个路线的多个测点一次性分派给两组人员。

    同一测点会同时保留一条胸径明细和一条土壤明细；两类作业互不覆盖。
    """
    route = _read_route(values)
    if route not in ROUTES:
        return _reject("分派必须写明路线（北线/南线）")
    trunk_team = str(
        _first(values, "胸径班组", "trunk_team", "测量班组", "测量组") or ""
    ).strip()
    soil_team = str(
        _first(values, "土壤班组", "soil_team", "采样班组", "土壤组") or ""
    ).strip()
    if not trunk_team or not soil_team:
        return _reject("分派必须分别写明胸径班组和土壤班组")

    raw_points = _first(values, "测点", "点位", "points", "测点列表") or []
    if isinstance(raw_points, str):
        raw_points = [
            part.strip() for part in raw_points.replace("，", ",").split(",") if part.strip()
        ]
    if not isinstance(raw_points, list) or not raw_points:
        return _reject("分派必须至少选择一个测点")
    codes: list[str] = []
    item_types: dict[str, str] = {}
    for item in raw_points:
        if isinstance(item, dict):
            code = str(item.get("点位") or item.get("测点") or item.get("point") or "").strip()
        else:
            code = str(item).strip()
        if not code:
            return _reject("测点编号不能为空")
        if code not in codes:
            codes.append(code)
        if isinstance(item, dict):
            kind = str(item.get("作业类型") or item.get("类型") or "全部").strip()
            if kind:
                item_types[code] = kind

    def _is_trunk(kind: str) -> bool:
        return kind in ("胸径", "trunk", "全部", "both", "all")

    def _is_soil(kind: str) -> bool:
        return kind in ("土壤", "采样", "soil", "全部", "both", "all")

    top_kind = str(_first(values, "作业类型", "类型", "scope") or "").strip()
    # 两类作业是否分派由“顶层/明细里出现过的类型”取并集决定；不能因为某条
    # 明细只写胸径就把整张单的土壤采样丢掉。
    all_kinds = set(item_types.values())
    if top_kind:
        all_kinds.add(top_kind)
    wants_trunk = not all_kinds or any(_is_trunk(kind) for kind in all_kinds)
    wants_soil = not all_kinds or any(_is_soil(kind) for kind in all_kinds)
    # 每个测点优先按自己的作业类型说明；没有单独说明时才跟随整单的类型集合。
    per_point_trunk = {
        code: _is_trunk(item_types[code]) if code in item_types else wants_trunk
        for code in codes
    }
    per_point_soil = {
        code: _is_soil(item_types[code]) if code in item_types else wants_soil
        for code in codes
    }
    wants_trunk = any(per_point_trunk.values())
    wants_soil = any(per_point_soil.values())
    if not wants_trunk and not wants_soil:
        return _reject("分派必须至少包含胸径或土壤作业")

    with store.transaction(documents=(DOCUMENT,)):
        rows = store.documents(DOCUMENT)
        for order in rows:
            for point in order["trunk_points"] + order["soil_points"]:
                if point["point"] not in codes or point["status"] in WITHDRAWN:
                    continue
                kind_trunk = point in order["trunk_points"]
                finished = point["status"] in TRUNK_DONE if kind_trunk else point["status"] in SOIL_DONE
                # 已完成但还没验收的结果也不允许再分派同一类作业，避免两个班组
                # 对同一点重复实测；验收后历史结果保留，同点同类不再重复分派。
                if finished and not point.get("accepted"):
                    finished = False
                wanted = (
                    per_point_trunk.get(point["point"])
                    if kind_trunk else per_point_soil.get(point["point"])
                )
                # 已完成的同类作业不阻塞新分派（不会再产生两个当前班组）。
                if finished or not wanted:
                    continue
                return _reject(
                    f"测点 {point['point']} 在补查单 {order['单号']} 仍有未完成"
                    f"的{TYPE_LABEL['trunk'] if kind_trunk else TYPE_LABEL['soil']}，不能重复分派"
                )
        new_id = _new_id(rows)
        order = {
            "id": new_id,
            "status": "已分派",
            "pending": True,
            "abnormal": False,
            "单号": str(values.get("单号") or "").strip() or f"JOIN-{new_id:04d}",
            "路线": route,
            "巡线人": str(values.get("巡线人") or "张巡查"),
            "胸径班组": trunk_team,
            "土壤班组": soil_team,
            "trunk_points": [
                {
                    "point": code,
                    "route": route,
                    "assigned_team": trunk_team,
                    "current_handler": None,
                    "status": "待领取",
                    "胸径CM": None,
                    "result": None,
                    "measured_by": None,
                    "record_id": None,
                    "adopted": False,
                    "补采位置": None,
                    "树号": values.get("树号"),
                }
                for code in codes
                if per_point_trunk[code]
            ] if wants_trunk else [],
            "soil_points": [
                {
                    "point": code,
                    "route": route,
                    "assigned_team": soil_team,
                    "current_handler": None,
                    "status": "待领取",
                    "补采位置": _sample_position(values, code, route),
                    "土样编号": None,
                    "检测结果": None,
                    "measured_by": None,
                    "uploaded": False,
                    "record_id": None,
                    "sample_route": None,
                    "树号": values.get("树号"),
                }
                for code in codes
                if per_point_soil[code]
            ] if wants_soil else [],
            "transfers": [],
            "transferred_points": [],
            "history": [
                f"{route} 分派：胸径 {', '.join(codes) if wants_trunk else '—'} / "
                f"土壤 {', '.join(codes) if wants_soil else '—'}"
            ],
        }
        _derive_text(order)
        _refresh(order)
        rows.append(order)
        return order, (
            f"联合补查单 {order['单号']} 已分派：胸径 {order['trunk_point_text']} → "
            f"{trunk_team}，土壤 {order['soil_point_text']} → {soil_team}"
        )


# ---------------------------------------------------------------------------
# 单测点动作
# ---------------------------------------------------------------------------

def apply_action(
    order_id: int, action: str, values: dict[str, Any]
) -> tuple[dict[str, Any] | None, str]:
    raw_action = str(action or "").strip()
    action = _canonical_action(raw_action)
    # “领取/接单/提交结果”不带具体对象时按作业类型落到对应动作。
    if raw_action in ("领取", "接单", "接单登记", "提交接单") and _read_type(values) == "soil":
        action = "领取土壤采样"
    if raw_action in ("提交结果", "上报结果") and _read_type(values) == "soil":
        action = "签收并回填土样"
    if action in ORDER_ACTIONS:
        return _apply_order_action(order_id, action, values)
    rule = ACTION_RULES.get(action)
    if rule is None:
        return _reject(f"动作「{action}」不在联合补查单可执行范围内")
    point_type, allowed, target = rule
    point_code = _read_point_code(values)
    if not point_code:
        return _reject("必须写明测点编号")
    supplied_type = _read_type(values)
    if supplied_type and supplied_type != point_type:
        return _reject(f"动作「{action}」只能作用于{TYPE_LABEL[point_type]}")

    with store.transaction(
        documents=(DOCUMENT,), modules=("trunk_measure", "soil_test")
    ):
        rows = store.documents(DOCUMENT)
        order = next((row for row in rows if row["id"] == order_id), None)
        if order is None:
            return _reject(f"联合补查单 {order_id} 不存在")
        point = _point(order, point_type, point_code)
        if point is None:
            # 改线后原单上的点可能只剩另一类作业，给出可接续的下一张单。
            nxt_id = _find_transfer_target(rows, order, point_type, point_code)
            if nxt_id is not None:
                return _reject(
                    f"补查单 {order['单号']} 上测点 {point_code} 的{TYPE_LABEL[point_type]}已转线，"
                    f"请在接续单 {nxt_id} 上操作"
                )
            return _reject(
                f"补查单 {order['单号']} 没有测点 {point_code} 的{TYPE_LABEL[point_type]}"
            )
        result = _do_action(order, point, point_type, action, allowed, target, values)
        if result[0] is not None:
            _derive_text(order)
            _refresh(order)
        return result


def _do_action(
    order: dict[str, Any],
    point: dict[str, Any],
    point_type: str,
    action: str,
    allowed: set[str],
    target: str,
    values: dict[str, Any],
) -> tuple[dict[str, Any] | None, str]:
    label = TYPE_LABEL[point_type]
    code = point["point"]
    if point["status"] not in allowed:
        return _reject(f"测点 {code} 的{label}当前为「{point['status']}」，不能执行「{action}」")
    if action in ("退回胸径复核", "退回土壤采样") and (
        point.get("accepted") or point.get("adopted")
    ):
        return _reject(f"测点 {code} 的{label}已验收，不能退回或重置")
    handler = _read_team(values)
    # 树号要在任何“写记录”的动作用到它之前就落到点明细上。
    tree_code = str(
        _first(values, "古树编号", "树号", "tree_code", "tree") or ""
    ).strip()
    if tree_code:
        point["古树编号"] = tree_code

    if action == "采用原胸径" and (point.get("accepted") or point.get("adopted")):
        return _reject(f"测点 {code} 的胸径已在原单上正式采用，无需重复采用")
    if target == "已接单" and action in ("领取胸径复核", "领取土壤采样"):
        if not handler:
            return _reject("领取现场作业必须写明班组")
        if point.get("current_handler"):
            return _reject(
                f"测点 {code} 的{label}已由{point['current_handler']}负责，"
                "同一类现场作业同时只能有一个当前班组"
            )
        if not _same_team(handler, point.get("assigned_team")):
            return _reject(
                f"测点 {code} 的{label}分派给{point.get('assigned_team')}，{handler}不能领取"
            )
        route = _read_route(values)
        if route and route != point.get("route"):
            return _reject(
                f"测点 {code} 的{label}当前在「{point.get('route')}」，"
                f"{handler}应按「{point.get('route')}」领取；改走另一条线请先提交改线"
            )

    if action == "提交胸径实测":
        diameter = str(values.get("胸径CM") if values.get("胸径CM") is not None else "").strip()
        if not diameter:
            return _reject(f"测点 {code} 提交胸径实测必须填写胸径CM")
        # 提交一个测点的胸径结果，必须且只能由该点当前的负责班组上报。
        if not point.get("current_handler"):
            return _reject(f"测点 {code} 尚未领取，不能提交结果")
        if not handler:
            return _reject(f"测点 {code} 的胸径复核由{point['current_handler']}负责，提交时必须写明班组")
        if not _same_team(handler, point["current_handler"]):
            return _reject(f"测点 {code} 当前由{point['current_handler']}负责，{handler}不能提交")
        point["胸径CM"] = diameter
        point["result"] = f"胸径 {diameter}CM"
        point["measured_by"] = point["current_handler"]
        point["record_id"] = _upsert_trunk_record(order, point, "已测量", tree_code or None)

    elif action == "采用原胸径":
        if not point.get("胸径CM"):
            return _reject(f"测点 {code} 还没有实测胸径，不能采用")
        point["adopted"] = True
        point["adopted_by"] = handler or str(values.get("验收人") or "巡护技师")
        if point.get("record_id") is not None:
            _set_trunk_record_status(point["record_id"], "已复核")
        else:
            record_id = _upsert_trunk_record(order, point, "已复核", tree_code or None)
            _set_trunk_record_status(record_id, "已复核")
            point["record_id"] = record_id
        _append_history(order, f"{code} 原胸径 {point['胸径CM']}CM 在原单上正式采用")

    elif action == "签收并回填土样":
        if point.get("uploaded"):
            return _reject(f"测点 {code} 的土样已上传，不能改填")
        if not point.get("current_handler"):
            return _reject(f"测点 {code} 尚未领取，不能签收")
        if not handler:
            return _reject(f"测点 {code} 的土样由{point['current_handler']}负责，签收时必须写明班组")
        if not _same_team(handler, point["current_handler"]):
            return _reject(f"测点 {code} 当前由{point['current_handler']}负责，{handler}不能签收")
        sample = str(values.get("土样编号") or "").strip()
        result = values.get("检测结果")
        if not sample:
            return _reject(f"测点 {code} 签收土样必须填写土样编号")
        if str(result if result is not None else "").strip() == "":
            return _reject(f"测点 {code} 回填土样必须填写检测结果")
        if _sample_in_use(order, code, sample):
            return _reject(f"土样编号 {sample} 已归属其他测点，不能重复提交同一次土样")
        position = str(values.get("采样点") or values.get("补采位置") or "").strip()
        if position:
            point["补采位置"] = position
        if not point.get("补采位置"):
            return _reject(f"测点 {code} 签收土样必须确认补采位置")
        point["土样编号"] = sample
        point["检测结果"] = str(result)
        point["measured_by"] = point["current_handler"]
        point["sample_route"] = point["route"]

    elif action in ("上传土样", "补传土样"):
        if not point.get("土样编号") or not point.get("检测结果"):
            return _reject(f"测点 {code} 还没有可上传的土样结果")
        error = _upload_soil(order, point)
        if error:
            return _reject(error)
        if action == "补传土样":
            point["upload_error"] = None

    elif action == "标记上传失败":
        if point.get("uploaded"):
            return _reject(f"测点 {code} 的土样已上传，不能标记上传失败")
        point["upload_error"] = str(values.get("说明") or "上传失败，等待补传")

    elif action == "重新采集土样":
        if point.get("uploaded"):
            return _reject(f"测点 {code} 的土样已上传，不能重新采集")
        if not _restart_soil_sampling(order, point):
            return _reject(f"测点 {code} 的土样已上传，不能重新采集")
        _append_history(order, f"{code} 的土样未上传，按新采样点重新采集，其他测点不受影响")

    elif action in ("退回胸径复核", "退回土壤采样"):
        point["return_note"] = str(values.get("说明") or "误选，单独退出本次分派")

    point["status"] = target
    if target == "已接单":
        # 重新采集沿用原当前班组，其他“领取”动作用请求里的班组。
        point["current_handler"] = handler or point.get("current_handler")
        point["assigned_team"] = point["current_handler"]
    elif target not in ("已完成", "已采用", "已回填", "上传失败"):
        point["current_handler"] = None

    if action in ("退回胸径复核", "退回土壤采样"):
        _append_history(order, f"{code} {label}单独退出，其他测点不受影响")
    if action == "采用原胸径":
        message = f"测点 {code} 的原胸径已正式采用"
    elif action == "上传土样":
        message = f"测点 {code} 的土样 {point.get('土样编号')} 已上传"
    elif action == "补传土样":
        message = f"测点 {code} 的土样 {point.get('土样编号')} 已单独补传"
    elif action == "标记上传失败":
        message = f"测点 {code} 的土样上传失败，其他测点不受影响"
    elif action == "重新采集土样":
        message = f"测点 {code} 已按新的采样点重新采集，等待回填"
    elif target == "已接单":
        message = f"测点 {code} 的{label}已由{handler}领取"
    elif target == "已回填":
        message = f"测点 {code} 的土样已签收并回填，等待上传"
    elif target == "已完成":
        message = f"测点 {code} 的{label}已提交"
    else:
        message = f"测点 {code} 的{label}已单独退出"
    return order, message


def chain(order_id: int) -> list[dict[str, Any]]:
    """从原单沿转线链列出整条作业链，便于核对跨线未完成项去了哪里。"""
    rows = store.documents(DOCUMENT)
    current = next((row for row in rows if row["id"] == order_id), None)
    if current is None:
        return []
    result = []
    seen: set[int] = set()
    stack = [current]
    while stack:
        order = stack.pop(0)
        if order["id"] in seen:
            continue
        seen.add(order["id"])
        result.append({
            "id": order["id"],
            "单号": order["单号"],
            "继续自": order.get("continued_from_order"),
            "状态": order["status"],
            "路线": order["路线"],
            "转线目标": order.get("transferred_points", []),
        })
        for target in order.get("transfers", []):
            next_order = next((row for row in rows if row["id"] == target["to_order"]), None)
            if next_order is not None:
                stack.append(next_order)
    return result


def _find_transfer_target(
    rows: list[dict[str, Any]], order: dict[str, Any], point_type: str, code: str
) -> int | None:
    for point in _point_list(order, point_type):
        if point["point"] == code and point.get("transfer_to_order"):
            nxt = point["transfer_to_order"]
            if nxt and any(row["id"] == nxt for row in rows):
                return int(nxt)
    return None


def _apply_order_action(
    order_id: int, action: str, values: dict[str, Any]
) -> tuple[dict[str, Any] | None, str]:
    kind = ORDER_ACTIONS[action]
    with store.transaction(documents=(DOCUMENT,), modules=("trunk_measure",)):
        rows = store.documents(DOCUMENT)
        order = next((row for row in rows if row["id"] == order_id), None)
        if order is None:
            return _reject(f"联合补查单 {order_id} 不存在")
        if kind == "group":
            return _group_claim(order, values)
        party = _read_team(values) or str(
            values.get("验收人") or values.get("班组") or "巡护技师"
        )
        _derive_text(order)
        _refresh(order)
        if kind in ("accept_point_trunk", "accept_point_soil"):
            point_type = "trunk" if kind == "accept_point_trunk" else "soil"
            code = _read_point_code(values)
            if not code:
                return _reject("按点验收必须写明测点编号")
            point = _point(order, point_type, code)
            if point is None:
                return _reject(
                    f"补查单 {order['单号']} 没有测点 {code} 的{TYPE_LABEL[point_type]}"
                )
            if point["status"] not in (TRUNK_DONE if point_type == "trunk" else SOIL_DONE):
                return _reject(
                    f"测点 {code} 的{TYPE_LABEL[point_type]}尚未完成，不能验收"
                )
            point["accepted_by"] = party
            point["accepted"] = True
            if point_type == "trunk":
                # 在原单上正式采用已实测的胸径，同时把胸径记录推进到“已复核”。
                point["adopted"] = True
                point["adopted_by"] = party
                point["status"] = "已采用"
                if point.get("record_id") is not None:
                    _set_trunk_record_status(int(point["record_id"]), "已复核")
            _append_history(order, f"{party} 采用测点 {code} 的{TYPE_LABEL[point_type]}结果")
            return order, (
                f"测点 {code} 的{TYPE_LABEL[point_type]}结果已在原单上正式采用；"
                "其他测点保持原状"
            )
        point_type = "trunk" if kind == "accept_trunk" else "soil" if kind == "accept_soil" else None
        if point_type is not None:
            if not order.get(f"{point_type}_complete"):
                return _reject(
                    f"补查单 {order['单号']} 的{TYPE_LABEL[point_type]}还有未完成测点，不能验收"
                )
            # 分类型验收只把这个类型置为“已验收”，另一类保持原状。
            order.setdefault("accepted_types", {})[point_type] = party
            for item in _point_list(order, point_type):
                if item["status"] in (TRUNK_DONE if point_type == "trunk" else SOIL_DONE):
                    item["accepted"] = True
                    item["accepted_by"] = party
                    if point_type == "trunk" and item.get("record_id") is not None:
                        _set_trunk_record_status(int(item["record_id"]), "已复核")
            _append_history(order, f"{party} 验收{TYPE_LABEL[point_type]}")
            if order.get("trunk_complete") and order.get("soil_complete"):
                order["status"] = "已验收"
                order["pending"] = False
            if not order["soil_points"] and point_type == "trunk":
                order["status"] = "已验收"
                order["pending"] = False
            elif not order["trunk_points"] and point_type == "soil":
                order["status"] = "已验收"
                order["pending"] = False
            return order, f"补查单 {order['单号']} 的{TYPE_LABEL[point_type]}已验收"
        if not order.get("trunk_complete") or not order.get("soil_complete"):
            return _reject(
                f"补查单 {order['单号']} 仍有未完成的复核，不能验收"
                f"（胸径完整：{order.get('trunk_complete')}，土壤完整：{order.get('soil_complete')}）"
            )
        order["status"] = "已验收"
        order["pending"] = False
        order["accepted_by"] = party
        _append_history(order, f"补查单 {order['单号']} 验收完成")
        return order, f"联合补查单 {order['单号']} 已验收"


def _group_claim(
    order: dict[str, Any], values: dict[str, Any]
) -> tuple[dict[str, Any] | None, str]:
    """整组领办：一个班组一次性领取本单上属于自己那类作业的全部未完成测点。

    任何一条测点已被别的班组领取、或另一类作业仍有未完成项时整组回滚，
    保证同一类现场作业不会出现两个当前负责班组。
    """
    point_type = _read_type(values) or "trunk"
    team = _read_team(values)
    if not team:
        return _reject("整组领办必须写明班组")
    points = _point_list(order, point_type)
    if not points:
        return _reject(f"补查单 {order['单号']} 没有{TYPE_LABEL[point_type]}作业")
    claimable = [p for p in points if p["status"] in ("待领取", "待接续")]
    if not claimable:
        return _reject(f"{TYPE_LABEL[point_type]}没有可领取的测点")
    for point in claimable:
        if point.get("current_handler") and not _same_team(point["current_handler"], team):
            return _reject(
                f"测点 {point['point']} 的{TYPE_LABEL[point_type]}已由{point['current_handler']}负责"
            )
        if not _same_team(point.get("assigned_team"), team):
            return _reject(
                f"测点 {point['point']} 的{TYPE_LABEL[point_type]}分派给{point.get('assigned_team')}，"
                f"{team}不能整组领办"
            )
    for point in claimable:
        point["status"] = "已接单"
        point["current_handler"] = team
        point["assigned_team"] = team
    _append_history(
        order, f"{team} 整组领办 {TYPE_LABEL[point_type]}：{_point_text(claimable)}"
    )
    _derive_text(order)
    _refresh(order)
    return order, (
        f"{team} 已整组领办 {TYPE_LABEL[point_type]} 测点 {_point_text(claimable)}；"
        "其他测点保持原状"
    )


def _sample_in_use(order: dict[str, Any], code: str, sample: str) -> bool:
    for point in order.get("soil_points", []):
        if point["point"] != code and point.get("土样编号") == sample:
            return True
    for other in store.documents(DOCUMENT):
        if other["id"] == order["id"]:
            continue
        for point in other.get("soil_points", []):
            if point.get("土样编号") == sample and point.get("uploaded"):
                return True
    return False


def _upsert_trunk_record(
    order: dict[str, Any], point: dict[str, Any], status: str, tree_code: str | None = None
) -> int:
    """把胸径结果落成树干测量记录；同一个测点只登记一次，不因后续动作重置。"""
    rows = store.rows("trunk_measure")
    existing = next(
        (
            row for row in rows
            if row.get("补查单号") == order["单号"]
            and row.get("测点") == point["point"]
        ),
        None,
    )
    if existing is not None:
        if status == "已复核":
            existing["status"] = "已复核"
            existing["pending"] = False
        return int(existing["id"])
    entry = {
        "id": _new_id(rows),
        "status": status,
        "pending": status != "已复核",
        "abnormal": False,
        "测量编号": f"JTRUN-{order['id']}-{point['point']}",
        "古树编号": point.get("古树编号") or point.get("树号") or f"TREE-{point['point']}",
        "胸径CM": point["胸径CM"],
        "地径CM": "—",
        "树高M": "—",
        "冠幅东西": "—",
        "冠幅南北": "—",
        "测量人": point.get("measured_by") or order.get("巡线人"),
        "补查单号": order["单号"],
        "测点": point["point"],
        "路线": point["route"],
    }
    rows.append(entry)
    return int(entry["id"])


def _set_trunk_record_status(record_id: int, status: str) -> None:
    rows = store.rows("trunk_measure")
    row = next((item for item in rows if item["id"] == record_id), None)
    if row is not None:
        row["status"] = status
        row["pending"] = False


def _restart_soil_sampling(order: dict[str, Any], point: dict[str, Any]) -> bool:
    """土样已回填但尚未上传时发现采样点不对：保留原记录，只重置这一个点的采集。"""
    if point.get("uploaded"):
        return False
    point["土样编号"] = None
    point["检测结果"] = None
    point["measured_by"] = None
    point["sample_route"] = None
    return True


def _upload_soil(order: dict[str, Any], point: dict[str, Any]) -> str | None:
    """上传单个采样点的土样；已上传过的点位只更新状态，绝不重复登记。"""
    if point.get("uploaded"):
        return None
    rows = store.rows("soil_test")
    duplicate = next(
        (
            row for row in rows
            if row.get("土样编号") == point.get("土样编号")
            and row.get("测点") not in (None, point["point"])
        ),
        None,
    )
    if duplicate is not None:
        return (
            f"土样 {point.get('土样编号')} 已归属测点 {duplicate.get('测点')}，不能重复上传"
        )
    entry = {
        "id": _new_id(rows),
        "status": "已检测",
        "pending": True,
        "abnormal": False,
        "检测编号": f"JSOIL-{order['id']}-{point['point']}",
        "古树编号": point.get("古树编号") or point.get("树号") or f"TREE-{point['point']}",
        "有机质含量": point.get("检测结果"),
        "pH值": "—",
        "速效氮": "—",
        "速效磷": "—",
        "检测人": point.get("measured_by") or order.get("巡线人"),
        "检测日期": "2026-12-07",
        "补查单号": order["单号"],
        "测点": point["point"],
        "补采位置": point.get("补采位置"),
        "土样编号": point.get("土样编号"),
        "路线": point.get("route"),
    }
    rows.append(entry)
    point["record_id"] = int(entry["id"])
    point["uploaded"] = True
    point["upload_error"] = None
    return None


# ---------------------------------------------------------------------------
# 改线与跨线接续
# ---------------------------------------------------------------------------

def change_route(
    order_id: int, point_code: str, values: dict[str, Any]
) -> tuple[dict[str, Any] | None, str]:
    """把某个测点的某一类作业从原线改到另一条线。

    另一类作业留在原单原线；被搬走的一类在原单记为“已转线”，并自动生成一张
    只含该测点该类作业的接续单，交给新班组领取。尚未提交结果的作业即使已经被
    领取，也允许改线：旧班组当场释放，接续单保持“待接续”。
    """
    point_type = _read_type(values)
    if point_type is None:
        return _reject("改线必须写明作业类型（胸径/土壤）")
    target_route = _read_route(values)
    if target_route not in ROUTES:
        return _reject("改线必须写明目标路线（北线/南线）")
    target_team = _read_team(values)
    if not target_team:
        return _reject("改线必须写明承接的新班组")
    if not point_code:
        return _reject("必须写明测点编号")

    with store.transaction(documents=(DOCUMENT,)):
        rows = store.documents(DOCUMENT)
        order = next((row for row in rows if row["id"] == order_id), None)
        if order is None:
            return _reject(f"联合补查单 {order_id} 不存在")
        point = _point(order, point_type, point_code)
        if point is None:
            return _reject(
                f"补查单 {order['单号']} 没有测点 {point_code} 的{TYPE_LABEL[point_type]}"
            )
        label = TYPE_LABEL[point_type]
        if point["status"] in TRUNK_DONE | SOIL_DONE:
            return _reject(f"测点 {point_code} 的{label}已完成，已验收的作业不能改线")
        if point["status"] not in ("待领取", "待接续", "已接单"):
            return _reject(f"测点 {point_code} 的{label}当前为「{point['status']}」，不能改线")
        if point["route"] == target_route:
            return _reject(f"测点 {point_code} 的{label}已经在{target_route}")

        released = point.get("current_handler")
        previous_route = point["route"]
        continuation_id = _new_id(rows)
        continuation = {
            "id": continuation_id,
            "status": "待接续",
            "pending": True,
            "abnormal": False,
            "单号": f"{order['单号']}-{point_type.upper()}-{point_code}",
            "路线": target_route,
            "巡线人": order.get("巡线人"),
            "胸径班组": target_team if point_type == "trunk" else "—",
            "土壤班组": target_team if point_type == "soil" else "—",
            "trunk_points": [],
            "soil_points": [],
            "transfers": [],
            "transferred_points": [],
            "continued_from_order": order["单号"],
            "history": [
                f"由补查单 {order['单号']} 转线：{point_code} 的{label}"
                f"由{previous_route}改走{target_route}"
            ],
        }
        moved_point = dict(point)
        moved_point.update({
            "route": target_route,
            "assigned_team": target_team,
            "current_handler": None,
            "status": "待接续",
            "continued_from": order["id"],
            "continued_from_order": order["单号"],
            "released_handler": released,
        })
        if released:
            moved_point["released_reason"] = (
                f"原班组{released}在{previous_route}的领办随改线撤销，改由{target_team}接续"
            )
        if point_type == "soil":
            position = str(values.get("补采位置") or values.get("采样点") or "").strip()
            if position:
                moved_point["补采位置"] = position
            moved_point["sample_route"] = None
        continuation["trunk_points" if point_type == "trunk" else "soil_points"] = [
            moved_point
        ]
        # 接续单只保留被搬走的那一类作业；另一类只在原单上，不随改线复制。
        continuation["trunk_point_text"] = (
            point_code if point_type == "trunk" else "—"
        )
        continuation["soil_point_text"] = (
            point_code if point_type == "soil" else "—"
        )
        continuation["route"] = target_route
        _derive_text(continuation)
        _refresh(continuation)
        rows.append(continuation)

        point["status"] = "已转线"
        point["current_handler"] = None
        point["original_status"] = point.get("original_status") or "待领取"
        point["transfer_to_order"] = continuation_id
        point["transfer_to_route"] = target_route
        point["transfer_to_team"] = target_team
        transfer = {
            "from_order": order["id"],
            "from_order_no": order["单号"],
            "point": point_code,
            "type": point_type,
            "type_label": label,
            "from_route": previous_route,
            "to_route": target_route,
            "to_team": target_team,
            "to_order": continuation_id,
            "to_order_no": continuation["单号"],
            "released_handler": released,
            "补采位置": moved_point.get("补采位置") if point_type == "soil" else None,
        }
        order["transfers"].append(transfer)
        order["transferred_points"].append({
            "point": point_code,
            "作业类型": label,
            "from_route": previous_route,
            "to_route": target_route,
            "to_team": target_team,
            "to_order": continuation_id,
            "to_order_no": continuation["单号"],
            "status": "待接续",
        })
        release_note = f"，并释放原班组 {released}" if released else ""
        _append_history(
            order,
            f"{point_code} 的{label}改走{target_route}/{target_team}{release_note}，"
            "另一类作业与既有结果保持不变",
        )
        _derive_text(order)
        _refresh(order)
        return order, (
            f"测点 {point_code} 的{label}已退出{previous_route}，"
            f"转入{target_route}/{target_team}（接续单 {continuation['单号']}）{release_note}；"
            "另一类作业保持原样"
        )


def continue_point(
    order_id: int, values: dict[str, Any]
) -> tuple[dict[str, Any] | None, str]:
    """在新单上接续跨线未完成项；只处理点名的测点那一类作业。"""
    point_type = _read_type(values)
    point_code = _read_point_code(values)
    if point_type is None or not point_code:
        return _reject("接续必须写明作业类型和测点编号")
    handler = _read_team(values)
    if not handler:
        return _reject("接续现场作业必须写明班组")
    with store.transaction(documents=(DOCUMENT,)):
        rows = store.documents(DOCUMENT)
        order = next((row for row in rows if row["id"] == order_id), None)
        if order is None:
            return _reject(f"联合补查单 {order_id} 不存在")
        point = _point(order, point_type, point_code)
        if point is None:
            return _reject(
                f"补查单 {order['单号']} 没有测点 {point_code} 的{TYPE_LABEL[point_type]}"
            )
        label = TYPE_LABEL[point_type]
        if point["status"] in TRUNK_DONE | SOIL_DONE:
            return _reject(f"测点 {point_code} 的{label}已完成，无需接续")
        if point.get("current_handler"):
            return _reject(f"测点 {point_code} 的{label}已由{point['current_handler']}负责")
        if point["status"] not in ("待领取", "待接续"):
            return _reject(
                f"测点 {point_code} 的{label}当前为「{point['status']}」，不是可接续的未完成项"
            )
        if not _same_team(handler, point.get("assigned_team")):
            return _reject(
                f"测点 {point_code} 的{label}分派给{point.get('assigned_team')}，{handler}不能接续"
            )
        route = _read_route(values)
        if route and route != point.get("route"):
            return _reject(
                f"测点 {point_code} 的{label}在{point.get('route')}，不能按{route}接续"
            )
        point["status"] = "已接单"
        point["current_handler"] = handler
        if values.get("补采位置") and point_type == "soil":
            point["补采位置"] = str(values["补采位置"])
        _append_history(order, f"{point_code} 的{label}由{handler}接续")
        _derive_text(order)
        _refresh(order)
        return order, f"测点 {point_code} 的{label}已由{handler}接续"


# ---------------------------------------------------------------------------
# 查询与复核视图
# ---------------------------------------------------------------------------

def related_orders(tree_code: str) -> list[dict[str, Any]]:
    """按古树编号/测点编号列联合补查单，供树干测量和土壤检测关联查询。"""
    result = []
    for order in store.documents(DOCUMENT):
        hit: list[tuple[str, dict[str, Any]]] = []
        for point_type in ("trunk", "soil"):
            for point in _point_list(order, point_type):
                if (
                    point.get("古树编号") == tree_code
                    or point.get("树号") == tree_code
                    or point.get("point") == tree_code
                ):
                    hit.append((point_type, point))
        if not hit:
            continue
        result.append({
            "id": order["id"],
            "单号": order["单号"],
            "status": order["status"],
            "路线": order["路线"],
            "测点": [
                {
                    "point": point["point"],
                    "作业类型": TYPE_LABEL[point_type],
                    "status": point["status"],
                    "当前班组": point.get("current_handler"),
                }
                for point_type, point in hit
            ],
        })
    return result


def available_actions() -> dict[str, Any]:
    """把单测点动作与整单动作列出来，方便前端和外部调用方按名称触发。"""
    return {
        "point_actions": {
            action: {
                "作业类型": TYPE_LABEL[kind],
                "允许前置状态": sorted(allowed),
                "目标状态": target,
            }
            for action, (kind, allowed, target) in ACTION_RULES.items()
        },
        "order_actions": {
            "整组领办": "按作业类型整组领取本单未完成测点",
            "验收补查单": "两类复核都完整后验收整单",
            "验收胸径复核": "只验收胸径一类",
            "验收土壤采样": "只验收土壤一类",
            "采用本点胸径": "在原单上正式采用某个已实测的胸径",
            "采用本点土样": "在原单上正式采用某个已到达的土样",
        },
        "aliases": dict(ACTION_ALIASES),
    }


def list_orders() -> list[dict[str, Any]]:
    return [dict(order) for order in store.documents(DOCUMENT)]


def order_summary(order: dict[str, Any]) -> dict[str, Any]:
    """补查单列表用的一行摘要：不改动明细，只补充几项易读字段。"""
    return {
        "id": order["id"],
        "单号": order["单号"],
        "status": order["status"],
        "pending": order["pending"],
        "路线": order["路线"],
        "巡线人": order.get("巡线人"),
        "胸径班组": order.get("胸径班组"),
        "土壤班组": order.get("土壤班组"),
        "trunk_point_text": _point_text(order["trunk_points"]),
        "soil_point_text": _point_text(order["soil_points"]),
        "trunk_complete": bool(order.get("trunk_complete")),
        "soil_complete": bool(order.get("soil_complete")),
        "胸径测点": order["trunk_points"],
        "土壤采样点": order["soil_points"],
        "转线记录": order.get("transfers", []),
    }


def get_order(order_id: int) -> dict[str, Any] | None:
    order = store.find_document(DOCUMENT, order_id)
    return dict(order) if order is not None else None


def _resolve_point(
    rows: list[dict[str, Any]], order: dict[str, Any], point_type: str, code: str
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """沿改线链取某测点该类作业当前所在的那一条明细。"""
    point = _point(order, point_type, code)
    current = order
    seen: set[int] = set()
    while point is not None and point.get("status") == "已转线":
        nxt = point.get("transfer_to_order")
        if not nxt or nxt in seen:
            break
        seen.add(nxt)
        target_order = next((row for row in rows if row["id"] == nxt), None)
        if target_order is None:
            break
        current = target_order
        point = _point(current, point_type, code)
    return point, current


def review(order_id: int) -> tuple[dict[str, Any] | None, str]:
    """树干测量复核列表：确认本路线哪些复核已完整，以及指定土样是否真正到达。"""
    rows = store.documents(DOCUMENT)
    order = next((row for row in rows if row["id"] == order_id), None)
    if order is None:
        return _reject(f"联合补查单 {order_id} 不存在")
    points: list[dict[str, Any]] = []
    codes: list[str] = []
    for point in order["trunk_points"] + order["soil_points"]:
        if point["point"] not in codes:
            codes.append(point["point"])
    for code in codes:
        trunk, trunk_order = _resolve_point(rows, order, "trunk", code)
        soil, soil_order = _resolve_point(rows, order, "soil", code)
        trunk_status = trunk["status"] if trunk else None
        soil_status = soil["status"] if soil else None
        trunk_ok = trunk_status in TRUNK_DONE
        soil_ok = soil_status in SOIL_DONE
        both_types = bool(trunk) and bool(soil)
        only_trunk = bool(trunk) and not bool(soil)
        only_soil = bool(soil) and not bool(trunk)
        withdrawn = (trunk_status in WITHDRAWN) or (soil_status in WITHDRAWN)
        points.append({
            "点位": code,
            "胸径CM": (trunk or {}).get("胸径CM"),
            "胸径状态": trunk_status,
            "胸径班组": (trunk or {}).get("measured_by") or (trunk or {}).get("assigned_team"),
            "胸径已采用": bool((trunk or {}).get("adopted")),
            "胸径已验收": bool((trunk or {}).get("accepted")),
            "土样已验收": bool((soil or {}).get("accepted")),
            "补采位置": (soil or {}).get("补采位置"),
            "土样编号": (soil or {}).get("土样编号"),
            "土样状态": soil_status,
            "土样是否到达": soil_ok,
            "土样班组": (soil or {}).get("measured_by") or (soil or {}).get("assigned_team"),
            "土样所在单": soil_order["单号"] if soil_order else None,
            "土样是否跨线": bool(soil_order and soil_order["id"] != order["id"]),
            "胸径是否跨线": bool(trunk_order and trunk_order["id"] != order["id"]),
            # 联合复核要求两类作业都完成；只分派了单类的单子按单类完成视为完整。
            "复核已完整": bool(
                (both_types and trunk_ok and soil_ok) or (only_trunk and trunk_ok)
                or (only_soil and soil_ok)
            ) and not withdrawn,
            "已退出": withdrawn,
            "缺少作业类型": None if both_types else "胸径与土壤两类均需分派",
        })
    open_points = [p for p in points if not p["已退出"]]
    complete_codes = [p["点位"] for p in points if p["复核已完整"]]
    return {
        "id": order["id"],
        "单号": order["单号"],
        "status": order["status"],
        "路线": order["路线"],
        "涉及路线": order.get("active_routes", [order["路线"]]),
        "trunk_complete": bool(order.get("trunk_complete")),
        "soil_complete": bool(order.get("soil_complete")),
        "同时分派两类作业": bool(order["trunk_points"]) and bool(order["soil_points"]),
        "胸径测点": order["trunk_points"],
        "土壤采样点": order["soil_points"],
        "转线记录": order["transfers"],
        "复核明细": points,
        "复核已完整点位": complete_codes,
        "胸径已完整点位": [
            p["点位"] for p in points if p["胸径状态"] in TRUNK_DONE
        ],
        "土样未到达点位": [p["点位"] for p in points if not p["土样是否到达"]],
        "全部复核已完整": (
            len(complete_codes) == len(open_points) if open_points else False
        ),
        "土样是否到达": {p["点位"]: p["土样是否到达"] for p in points},
        "既有结果可查": {
            p["点位"]: {
                "胸径CM": p["胸径CM"],
                "胸径状态": p["胸径状态"],
                "土样编号": p["土样编号"],
                "土样状态": p["土样状态"],
            }
            for p in points
        },
    }, ""


def point_status(point_type: str, point_code: str) -> dict[str, Any]:
    """跨线查询某个测点某类作业当前由谁负责、是否还有未完成项。"""
    normalized = _normalize_type(point_type)
    if normalized is None:
        return {"ok": False, "message": "作业类型只能是胸径或土壤"}
    items: list[dict[str, Any]] = []
    for order in store.documents(DOCUMENT):
        point = _point(order, normalized, point_code)
        if point is None:
            continue
        items.append({
            "单号": order["单号"],
            "order_id": order["id"],
            "路线": point.get("route"),
            "状态": point["status"],
            "当前班组": point.get("current_handler"),
            "分派班组": point.get("assigned_team"),
        })
    active = [
        item for item in items
        if item["状态"] not in TRUNK_DONE | SOIL_DONE | WITHDRAWN
    ]
    current = [item for item in items if item["当前班组"]]
    # 同一个测点同一类作业只保留一条有效明细；两条未完成说明发生了重复分派。
    # 不同单号上的“已转线/已退回”历史记录不算重复。
    duplicate_active = len(active) > 1
    duplicate_handler = len(current) > 1
    return {
        "ok": True,
        "测点": point_code,
        "作业类型": TYPE_LABEL[normalized],
        "记录": items,
        "未完成": active,
        "当前负责班组": [item["当前班组"] for item in current],
        "最多一个当前班组": not duplicate_handler,
        "重复未完成": duplicate_active,
        "可接续": bool(active),
    }


def review_list() -> list[dict[str, Any]]:
    """树干测量的复核列表：每张单一眼看到哪些点已完整、哪些土样还没到。"""
    result = []
    for order in store.documents(DOCUMENT):
        snapshot, _message = review(order["id"])
        result.append({
            "id": order["id"],
            "单号": order["单号"],
            "路线": order["路线"],
            "status": order["status"],
            "pending": order["pending"],
            "胸径测点": snapshot["胸径测点"],
            "土壤采样点": snapshot["土壤采样点"],
            "复核明细": snapshot["复核明细"],
            "复核已完整点位": snapshot["复核已完整点位"],
            "全部复核已完整": snapshot["全部复核已完整"],
            "土样是否到达": snapshot["土样是否到达"],
            "胸径已完整点位": snapshot.get("胸径已完整点位", []),
            "土样未到达点位": snapshot.get("土样未到达点位", []),
        })
    return result
