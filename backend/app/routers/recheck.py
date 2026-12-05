"""虫霉复查失败恢复接口：点位复检凭证的签发、离线上报、换组交接、观察登记与独立办结。

路径统一挂在 /api/recheck 下，与通用 /api/{module} 资源路由分开，
避免动态模块路由抢先匹配；业务判断全部在 app.services.recheck 中完成。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.services.recheck import RecheckError, recheck_service

router = APIRouter(prefix="/api/recheck", tags=["虫霉复查"])


class Result(BaseModel):
    ok: bool
    message: str
    point: dict[str, Any] | None = None
    detail: dict[str, Any] | None = None


class IssuePayload(BaseModel):
    team: str = Field(description="受委托巡查组")
    device: str = Field(description="经校准合格的补测设备")
    cabinet_no: str | None = Field(default=None, description="柜体编号，缺省按点位生成")
    operator: str = ""


class OfflineStartPayload(BaseModel):
    team: str
    report_time: str | None = None
    note: str = ""


class HandoverPayload(BaseModel):
    old_voucher_id: str
    successor_team: str
    replacement_device: str
    operator: str = ""


class VoucherRefPayload(BaseModel):
    old_voucher_id: str


class ObservationPayload(BaseModel):
    source: str = Field(description="补测采样 或 旧阴性")
    observed_on: str
    result: str
    observer: str
    voucher_id: str | None = None
    device: str = ""
    online: bool = True
    note: str = ""


class ClosePayload(BaseModel):
    operator: str
    conclusion: str = ""


def _run(fn, *args, **kwargs) -> Result:
    try:
        point = fn(*args, **kwargs)
    except RecheckError as exc:
        return Result(ok=False, message=str(exc))
    return Result(ok=True, message="操作成功", point=point)


@router.get("/points", response_model=dict)
def list_points() -> dict[str, Any]:
    """环境监控点位复检凭证列表：确认每个点位当前谁能开始 A2 加测。"""
    return recheck_service.dashboard()


@router.get("/points/{entry_id}", response_model=dict)
def get_point(entry_id: int) -> dict[str, Any]:
    try:
        return recheck_service.get_point(entry_id)
    except RecheckError as exc:
        return {"ok": False, "message": str(exc)}


@router.get("/points/{entry_id}/reconcile", response_model=dict)
def reconcile(entry_id: int) -> dict[str, Any]:
    """恢复联网后核对旧凭证与替换凭证各自的后续操作。"""
    try:
        return recheck_service.reconcile(entry_id)
    except RecheckError as exc:
        return {"ok": False, "message": str(exc)}


@router.post("/points/{entry_id}/vouchers", response_model=Result)
def issue_voucher(entry_id: int, payload: IssuePayload) -> Result:
    return _run(
        recheck_service.issue_voucher,
        entry_id,
        team=payload.team,
        device=payload.device,
        cabinet_no=payload.cabinet_no,
        operator=payload.operator,
    )


@router.post("/points/{entry_id}/vouchers/{voucher_id}/offline-start", response_model=Result)
def start_offline(entry_id: int, voucher_id: str, payload: OfflineStartPayload) -> Result:
    return _run(
        recheck_service.start_offline,
        entry_id,
        voucher_id,
        team=payload.team,
        report_time=payload.report_time,
        note=payload.note,
    )


@router.post("/points/{entry_id}/handover", response_model=Result)
def request_handover(entry_id: int, payload: HandoverPayload) -> Result:
    return _run(
        recheck_service.request_handover,
        entry_id,
        payload.old_voucher_id,
        successor_team=payload.successor_team,
        replacement_device=payload.replacement_device,
        operator=payload.operator,
    )


@router.post("/points/{entry_id}/handover/confirm", response_model=Result)
def confirm_handover(entry_id: int, payload: VoucherRefPayload) -> Result:
    return _run(recheck_service.confirm_handover, entry_id, payload.old_voucher_id)


@router.post("/points/{entry_id}/observations", response_model=Result)
def register_observation(entry_id: int, payload: ObservationPayload) -> Result:
    return _run(
        recheck_service.register_observation,
        entry_id,
        source=payload.source,
        observed_on=payload.observed_on,
        result=payload.result,
        observer=payload.observer,
        voucher_id=payload.voucher_id,
        device=payload.device,
        online=payload.online,
        note=payload.note,
    )


@router.post("/points/{entry_id}/close", response_model=Result)
def close_point(entry_id: int, payload: ClosePayload) -> Result:
    return _run(
        recheck_service.close_point,
        entry_id,
        operator=payload.operator,
        conclusion=payload.conclusion,
    )
