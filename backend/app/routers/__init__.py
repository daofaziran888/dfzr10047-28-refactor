"""业务路由汇总：隔离证据与核验链路固定路径先注册，模块资源路由后注册。"""
from __future__ import annotations

from app.routers import quarantine_evidence, resource

ROUTERS = [quarantine_evidence, resource]
