"""虫霉防治领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

复查失败恢复相关的凭证、观察与交接流转见 app.services.recheck，
本服务只负责在记录进入「需复查」时初始化本轮复查上下文（轮次、点位、有效区间）。
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 复查终态：点位凭有效观察独立办结后进入，办结记录不再接受新凭证或新观察。
RECHECK_CLOSED = "复查办结"
# 复查凭证的可执行状态：同柜同轮同一时刻只允许一张凭证处于这些状态。
EXECUTABLE_VOUCHER_STATUS = ("已领取", "已开始", "执行中")
# 交接冻结状态：旧凭证与接替凭证都暂停执行，等待恢复联网后核对。
HANDOVER_PENDING = "待交接"
VOID_VOUCHER_STATUS = "已作废"


class PestControlService(BaseModuleService):
    MODULE = "pest_control"
    ENTITY = "防治记录"
    OPERATION_TERM = "放置监测"
    ACTION_HOLD = None
    LIST_FIELDS = ["监测区域", "点位编号", "虫害种类", "霉变程度", "处理方法", "处理效果",
                   "操作人", "处理日期", "备注说明"]
    REQUIRED_FIELDS = ["监测区域", "虫害种类", "霉变程度"]
    STATUS_ORDER = ["待检查", "已检查", "发现异常", "已处理", "需复查", RECHECK_CLOSED]
    ACTION_RULES = {"放置监测": "已检查", "检查结果": "发现异常", "发现异常": "已处理", "处理完成": "需复查"}
    NEGATIVE_ACTIONS = []

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry, message = super()._run_action(entry_id, action)
        if entry is None:
            return entry, message
        # 进入需复查时开启新一轮复查上下文；已办结或已在复查轮次中的记录不重复初始化。
        if entry.get("status") == "需复查" and not entry.get("复查轮次"):
            self._init_recheck_round(entry)
        return entry, message

    def _init_recheck_round(self, entry: dict[str, Any]) -> None:
        """初始化本轮复查：点位编号、有效区间和凭证/观察容器。

        有效区间从处理日期（处理后的时间点）起算，默认 30 天；
        临柜旧记录的观察时间早于区间起点，不能充当本轮有效观察。
        """
        point_code = str(entry.get("点位编号") or "", ).strip() or f"P{entry['id']}"
        entry["点位编号"] = point_code
        start_text = str(entry.get("处理日期") or "").strip()
        try:
            start = date.fromisoformat(start_text)
        except ValueError:
            start = date.today()
        end = start + timedelta(days=30)
        entry["复查轮次"] = 1
        entry["有效区间起"] = start.isoformat()
        entry["有效区间止"] = end.isoformat()
        entry["复检凭证"] = []
        entry["观察记录"] = []
        entry["复查结论"] = None

    def recheck_points(self) -> list[dict[str, Any]]:
        """返回所有进入复查流程（含已办结）的点位记录。"""
        return [
            row for row in store.rows(self.MODULE)
            if row.get("复查轮次") or row.get("status") == RECHECK_CLOSED
        ]
