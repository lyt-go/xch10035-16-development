"""业务路由汇总：跨模块路由必须优先注册，避免被动态/{module}路由抢先匹配。"""
from __future__ import annotations

from fastapi import APIRouter

from app.routers import cross_module, joint_supplement, resource


class _Standalone:
    def __init__(self, router):
        self.router = router


def _underscore_alias(module) -> _Standalone:
    """把联合补查接口再挂一份 /api/joint_supplement，贴合模块 key 的命名习惯。"""
    source = module.router
    alias = APIRouter(tags=["联合补查"])
    base = "/api/joint-supplement"
    for route in source.routes:
        path = route.path[len(base):] if route.path.startswith(base) else route.path
        alias.add_api_route(
            f"/api/joint_supplement{path}",
            route.endpoint,
            methods=list(getattr(route, "methods", []) or []),
            include_in_schema=False,
        )
    return _Standalone(alias)


ROUTERS = [cross_module, joint_supplement, _underscore_alias(joint_supplement), resource]
