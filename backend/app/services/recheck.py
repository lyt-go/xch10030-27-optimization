"""虫霉复查失败恢复领域服务。

场景：防治记录处理完成后进入「需复查」，按点位签发复检凭证（采样委托）。
巡查组可能离线、可能无法完成采样，需要换组接替。本服务保证：

- 同柜同轮同一时刻只有一张可执行采样委托；接替期间新旧凭证全部冻结为「待交接」，
  恢复联网核对后旧凭证作废、替换凭证才可继续执行。
- 观察区分出处：「补测采样」是本轮凭证下的实际取证，落在处理后的有效区间内才有效；
  「旧阴性」是临柜旧记录，留存但始终判无效，不能直接代替本轮复查。
- 满足条件的独立点位可单独办结；已办结记录的凭证与观察全部封存，不得替换。
- 已发生的实测按原编号留存，换组后的取证通过「接替自」链条可核对。
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from app.services.pest_control import (
    EXECUTABLE_VOUCHER_STATUS,
    HANDOVER_PENDING,
    RECHECK_CLOSED,
    VOID_VOUCHER_STATUS,
)
from app.store import store

MODULE = "pest_control"

OBS_SOURCE_NEW = "补测采样"
OBS_SOURCE_LEGACY = "旧阴性"


class RecheckError(Exception):
    """复查流转不满足业务条件。"""


class RecheckService:
    # ── 查询 ────────────────────────────────────────────────────────

    def dashboard(self) -> dict[str, Any]:
        """环境监控视角的点位复检凭证列表，标明每个点位当前谁能开始加测。"""
        points = []
        for row in store.rows(MODULE):
            if not row.get("复查轮次") and row.get("status") != RECHECK_CLOSED:
                continue
            points.append(self._point_view(row))
        return {"points": points, "total": len(points)}

    def get_point(self, entry_id: int) -> dict[str, Any]:
        entry = self._require_point(entry_id)
        return self._point_view(entry)

    def reconcile(self, entry_id: int) -> dict[str, Any]:
        """恢复联网后核对旧凭证与替换凭证各自的后续操作。"""
        entry = self._require_point(entry_id)
        voucher_views = []
        for voucher in entry.get("复检凭证", []):
            voucher_views.append({
                "编号": voucher["编号"],
                "巡查组": voucher.get("巡查组"),
                "状态": voucher.get("状态"),
                "离线": voucher.get("离线", False),
                "接替自": voucher.get("接替自"),
                "实际采样数": len(voucher.get("实际采样", [])),
                "后续操作": self._follow_up(voucher),
            })
        executable = [v for v in entry["复检凭证"] if v["状态"] in EXECUTABLE_VOUCHER_STATUS]
        valid_obs = [o for o in entry.get("观察记录", []) if o.get("有效")]
        return {
            "点位编号": entry.get("点位编号"),
            "轮次": entry.get("复查轮次"),
            "凭证核对": voucher_views,
            "可执行凭证数": len(executable),
            "有效观察数": len(valid_obs),
            "可办结": len(valid_obs) > 0 and entry.get("status") != RECHECK_CLOSED,
            "已办结": entry.get("status") == RECHECK_CLOSED,
            "有效复检编号": self._effective_recheck(entry),
        }

    # ── 凭证签发与执行 ──────────────────────────────────────────────

    def issue_voucher(
        self,
        entry_id: int,
        *,
        team: str,
        device: str,
        cabinet_no: str | None = None,
        operator: str = "",
    ) -> dict[str, Any]:
        """环境监控为某点位某轮次签发（委托领取）一张可执行采样凭证。"""
        with store.edit(MODULE):
            entry = self._require_point(entry_id)
            self._ensure_open(entry)
            team = str(team or "").strip()
            device = str(device or "").strip()
            if not team or not device:
                raise RecheckError("巡查组与补测设备为必填项")
            cabinet = cabinet_no or f"柜{entry['点位编号']}"
            self._ensure_no_executable(entry, cabinet)
            voucher = {
                "编号": self._next_voucher_no(),
                "轮次": entry["复查轮次"],
                "柜体编号": cabinet,
                "点位编号": entry["点位编号"],
                "巡查组": team,
                "替代设备": device,
                "状态": "已领取",
                "离线": False,
                "开始时间": None,
                "离线上报时间": None,
                "接替自": None,
                "交接请求时间": None,
                "作废时间": None,
                "实际采样": [],
                "签发人": operator,
                "备注": "",
            }
            entry["复检凭证"].append(voucher)
            return self._point_view(entry)

    def start_offline(
        self,
        entry_id: int,
        voucher_id: str,
        *,
        team: str,
        report_time: str | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """巡查组在柜边离线上报开始：凭证转为已开始并标记离线，恢复联网后可补传取证。"""
        with store.edit(MODULE):
            entry = self._require_point(entry_id)
            self._ensure_open(entry)
            voucher = self._require_voucher(entry, voucher_id)
            if voucher["巡查组"] != team:
                raise RecheckError(f"凭证{voucher_id}不属于{team}，不能由该组上报开始")
            if voucher["状态"] not in ("已领取", "已开始"):
                raise RecheckError(f"凭证状态为「{voucher['状态']}」，不能离线上报开始")
            stamp = report_time or datetime.now().isoformat(timespec="seconds")
            voucher["状态"] = "已开始"
            voucher["离线"] = True
            voucher["开始时间"] = stamp
            voucher["离线上报时间"] = stamp
            voucher["备注"] = note or voucher.get("备注", "")
            return self._point_view(entry)

    # ── 换组交接 ────────────────────────────────────────────────────

    def request_handover(
        self,
        entry_id: int,
        old_voucher_id: str,
        *,
        successor_team: str,
        replacement_device: str,
        operator: str = "",
    ) -> dict[str, Any]:
        """环境监控提交第二组接替请求：旧凭证冻结，生成同状态冻结的替换凭证。

        冻结期间同柜同轮不存在任何可执行委托，满足唯一性约束；
        待恢复联网核对（confirm_handover）后替换凭证才生效。
        """
        with store.edit(MODULE):
            entry = self._require_point(entry_id)
            self._ensure_open(entry)
            old = self._require_voucher(entry, old_voucher_id)
            successor_team = str(successor_team or "").strip()
            replacement_device = str(replacement_device or "").strip()
            if not successor_team or not replacement_device:
                raise RecheckError("接替巡查组与替代设备为必填项")
            if old["状态"] not in EXECUTABLE_VOUCHER_STATUS:
                raise RecheckError(f"旧凭证状态为「{old['状态']}」，不能发起接替")
            if any(v.get("接替自") == old_voucher_id for v in entry["复检凭证"]):
                raise RecheckError(f"凭证{old_voucher_id}已存在接替请求，不能重复提交")
            stamp = datetime.now().isoformat(timespec="seconds")
            old["状态"] = HANDOVER_PENDING
            old["交接请求时间"] = stamp
            replacement = {
                "编号": self._next_voucher_no(),
                "轮次": entry["复查轮次"],
                "柜体编号": old["柜体编号"],
                "点位编号": entry["点位编号"],
                "巡查组": successor_team,
                "替代设备": replacement_device,
                "状态": HANDOVER_PENDING,
                "离线": False,
                "开始时间": None,
                "离线上报时间": None,
                "接替自": old_voucher_id,
                "交接请求时间": stamp,
                "作废时间": None,
                "实际采样": [],
                "签发人": operator,
                "备注": "接替请求待联网核对",
            }
            entry["复检凭证"].append(replacement)
            return self._point_view(entry)

    def confirm_handover(self, entry_id: int, old_voucher_id: str) -> dict[str, Any]:
        """恢复联网后核对交接：旧凭证无实际采样才准作废，替换凭证随即成为唯一可执行委托。"""
        with store.edit(MODULE):
            entry = self._require_point(entry_id)
            self._ensure_open(entry)
            old = self._require_voucher(entry, old_voucher_id)
            if old["状态"] != HANDOVER_PENDING:
                raise RecheckError(f"旧凭证状态为「{old['状态']}」，不在待交接核对环节")
            if old.get("实际采样"):
                raise RecheckError(
                    f"旧凭证{old_voucher_id}已提交实际采样{old['实际采样']}，不能作废，应继续由原巡查组完成"
                )
            replacement = next(
                (v for v in entry["复检凭证"] if v.get("接替自") == old_voucher_id), None
            )
            if replacement is None:
                raise RecheckError(f"未找到凭证{old_voucher_id}的替换凭证")
            if replacement["状态"] != HANDOVER_PENDING:
                raise RecheckError(f"替换凭证状态为「{replacement['状态']}」，无法完成交接核对")
            stamp = datetime.now().isoformat(timespec="seconds")
            old["状态"] = VOID_VOUCHER_STATUS
            old["作废时间"] = stamp
            replacement["状态"] = "已领取"
            replacement["备注"] = f"联网核对通过，{stamp} 接替生效"
            return self._point_view(entry)

    # ── 观察登记（旧阴性 / 补测采样）────────────────────────────────

    def register_observation(
        self,
        entry_id: int,
        *,
        source: str,
        observed_on: str,
        result: str,
        observer: str,
        voucher_id: str | None = None,
        device: str = "",
        online: bool = True,
        note: str = "",
    ) -> dict[str, Any]:
        """登记一条复查观察。出处必须二选一：补测采样（本轮取证）或旧阴性（临柜旧记录）。"""
        with store.edit(MODULE):
            entry = self._require_point(entry_id)
            self._ensure_open(entry)
            if source not in (OBS_SOURCE_NEW, OBS_SOURCE_LEGACY):
                raise RecheckError("观察出处只能是「补测采样」或「旧阴性」")
            observed_on = str(observed_on or "").strip()
            result = str(result or "").strip()
            observer = str(observer or "").strip()
            if not observed_on or not result or not observer:
                raise RecheckError("观察日期、观察结果和观察人为必填项")
            try:
                observed = date.fromisoformat(observed_on)
            except ValueError as exc:
                raise RecheckError("观察日期格式应为 YYYY-MM-DD") from exc

            voucher = None
            if source == OBS_SOURCE_NEW:
                if not voucher_id:
                    raise RecheckError("补测采样必须挂接一张本轮复检凭证")
                voucher = self._require_voucher(entry, voucher_id)
                if voucher["状态"] not in EXECUTABLE_VOUCHER_STATUS:
                    raise RecheckError(
                        f"凭证{voucher_id}状态为「{voucher['状态']}」，不是可执行采样委托"
                    )
                if not online:
                    # 离线取证允许先登记，凭证保持离线标记，联网后仍按同一编号核对。
                    voucher["离线"] = True

            valid, reason = self._evaluate(entry, source, observed, bool(voucher), result)
            observation = {
                "编号": self._next_obs_no(),
                "出处": source,
                "凭证编号": voucher_id if source == OBS_SOURCE_NEW else None,
                "轮次": entry["复查轮次"],
                "点位编号": entry["点位编号"],
                "观察日期": observed_on,
                "观察结果": result,
                "观察人": observer,
                "设备": device or (voucher.get("替代设备", "") if voucher else ""),
                "联网状态": "在线" if online else "离线",
                "有效": valid,
                "无效原因": reason,
                "备注": note,
                "登记时间": datetime.now().isoformat(timespec="seconds"),
            }
            entry["观察记录"].append(observation)
            if voucher is not None:
                voucher["实际采样"].append(observation["编号"])
                if voucher["状态"] == "已开始":
                    voucher["状态"] = "执行中"
            return self._point_view(entry)

    # ── 独立办结 ────────────────────────────────────────────────────

    def close_point(self, entry_id: int, *, operator: str, conclusion: str) -> dict[str, Any]:
        """满足条件的独立点位单独办结：至少一条本轮有效补测观察，不影响其他待复查点位。"""
        with store.edit(MODULE):
            entry = self._require_point(entry_id)
            self._ensure_open(entry)
            valid = [o for o in entry.get("观察记录", []) if o.get("有效")]
            if not valid:
                raise RecheckError("缺少本轮有效补测观察，临柜旧阴性不能直接代替，不能办结")
            effective = valid[-1]
            entry["status"] = RECHECK_CLOSED
            entry["pending"] = False
            entry["abnormal"] = False
            entry["复查结论"] = {
                "结论": conclusion or "复查合格，未见虫霉活动",
                "依据观察": effective["编号"],
                "依据凭证": effective.get("凭证编号"),
                "办结人": operator,
                "办结时间": datetime.now().isoformat(timespec="seconds"),
            }
            for voucher in entry["复检凭证"]:
                if voucher["状态"] in EXECUTABLE_VOUCHER_STATUS or voucher["状态"] == HANDOVER_PENDING:
                    voucher["状态"] = "已办结" if effective.get("凭证编号") == voucher["编号"] else VOID_VOUCHER_STATUS
            return self._point_view(entry)

    # ── 内部规则 ────────────────────────────────────────────────────

    def _require_point(self, entry_id: int) -> dict[str, Any]:
        entry = store.find(MODULE, entry_id)
        if entry is None:
            raise RecheckError(f"防治记录 {entry_id} 不存在或已归档")
        if not entry.get("复查轮次") and entry.get("status") != RECHECK_CLOSED:
            raise RecheckError(f"防治记录 {entry_id} 尚未进入需复查流程，没有点位复检凭证")
        return entry

    @staticmethod
    def _ensure_open(entry: dict[str, Any]) -> None:
        if entry.get("status") == RECHECK_CLOSED:
            raise RecheckError(f"点位{entry.get('点位编号')}已复查办结，记录封存不能再变更")

    @staticmethod
    def _require_voucher(entry: dict[str, Any], voucher_id: str) -> dict[str, Any]:
        voucher = next((v for v in entry.get("复检凭证", []) if v["编号"] == voucher_id), None)
        if voucher is None:
            raise RecheckError(f"凭证{voucher_id}不存在于点位{entry.get('点位编号')}")
        return voucher

    @staticmethod
    def _ensure_no_executable(entry: dict[str, Any], cabinet: str) -> None:
        """同柜同轮唯一性：已有可执行（含待交接冻结）委托时拒绝再签发。"""
        conflict = next(
            (v for v in entry["复检凭证"]
             if v["柜体编号"] == cabinet
             and v["轮次"] == entry["复查轮次"]
             and v["状态"] in EXECUTABLE_VOUCHER_STATUS + (HANDOVER_PENDING,)),
            None,
        )
        if conflict is not None:
            raise RecheckError(
                f"{cabinet}第{entry['复查轮次']}轮已有凭证{conflict['编号']}（{conflict['状态']}），"
                "同柜同轮不能同时存在两张可执行采样委托"
            )

    def _evaluate(
        self,
        entry: dict[str, Any],
        source: str,
        observed: date,
        has_voucher: bool,
        result: str,
    ) -> tuple[bool, str]:
        """有效观察须覆盖实查点位并落在处理后的有效区间内，且必须是本轮补测采样。"""
        if source == OBS_SOURCE_LEGACY:
            return False, "临柜旧阴性记录不属于本轮补测，不满足本次复查条件，仅留存备查"
        start = date.fromisoformat(entry["有效区间起"])
        end = date.fromisoformat(entry["有效区间止"])
        if not (start <= observed <= end):
            return False, f"观察日期{observed.isoformat()}不在处理后的有效区间{start}至{end}内"
        if not has_voucher:
            return False, "补测采样未挂接本轮可执行凭证"
        if not result.strip():
            return False, "观察结果为空，不能作为有效取证"
        return True, ""

    @staticmethod
    def _follow_up(voucher: dict[str, Any]) -> str:
        status = voucher["状态"]
        if status == VOID_VOUCHER_STATUS:
            return "旧凭证已作废，其记录仅作历史留存，不得再提交采样"
        if status == HANDOVER_PENDING:
            return "交接冻结中：恢复联网后核对实际采样情况，再决定作废或继续"
        if status == "已办结":
            return "凭证随点位办结封存"
        if status in EXECUTABLE_VOUCHER_STATUS:
            return "当前可执行委托：由该巡查组继续补测采样并提交有效观察"
        return "无"

    @staticmethod
    def _effective_recheck(entry: dict[str, Any]) -> str | None:
        """最后只保留一份有效复检：返回办结所依据的观察编号。"""
        conclusion = entry.get("复查结论")
        if conclusion:
            return conclusion.get("依据观察")
        valid = [o for o in entry.get("观察记录", []) if o.get("有效")]
        return valid[-1]["编号"] if valid else None

    def _point_view(self, entry: dict[str, Any]) -> dict[str, Any]:
        vouchers = entry.get("复检凭证", [])
        executable = [v for v in vouchers if v["状态"] in EXECUTABLE_VOUCHER_STATUS]
        observations = entry.get("观察记录", [])
        return {
            "记录id": entry["id"],
            "点位编号": entry.get("点位编号"),
            "监测区域": entry.get("监测区域"),
            "状态": entry.get("status"),
            "轮次": entry.get("复查轮次"),
            "有效区间": [entry.get("有效区间起"), entry.get("有效区间止")],
            "凭证": [
                {
                    "编号": v["编号"],
                    "巡查组": v.get("巡查组"),
                    "替代设备": v.get("替代设备"),
                    "柜体编号": v.get("柜体编号"),
                    "状态": v.get("状态"),
                    "离线": v.get("离线", False),
                    "接替自": v.get("接替自"),
                    "实际采样": list(v.get("实际采样", [])),
                    "can_start": v["状态"] in EXECUTABLE_VOUCHER_STATUS,
                }
                for v in vouchers
            ],
            "观察": [
                {
                    "编号": o["编号"],
                    "出处": o["出处"],
                    "凭证编号": o.get("凭证编号"),
                    "观察日期": o["观察日期"],
                    "观察结果": o["观察结果"],
                    "观察人": o["观察人"],
                    "联网状态": o.get("联网状态"),
                    "有效": o["有效"],
                    "无效原因": o.get("无效原因", ""),
                }
                for o in observations
            ],
            "可执行凭证": [v["编号"] for v in executable],
            "有效观察数": sum(1 for o in observations if o.get("有效")),
            "已办结": entry.get("status") == RECHECK_CLOSED,
            "复查结论": entry.get("复查结论"),
        }

    @staticmethod
    def _next_voucher_no() -> str:
        max_no = 0
        for row in store.rows(MODULE):
            for voucher in row.get("复检凭证", []):
                try:
                    max_no = max(max_no, int(str(voucher["编号"]).split("-", 1)[1]))
                except (IndexError, ValueError):
                    continue
        return f"RC-{max_no + 1:04d}"

    @staticmethod
    def _next_obs_no() -> str:
        max_no = 0
        for row in store.rows(MODULE):
            for obs in row.get("观察记录", []):
                try:
                    max_no = max(max_no, int(str(obs["编号"]).split("-", 1)[1]))
                except (IndexError, ValueError):
                    continue
        return f"OB-{max_no + 1:04d}"


recheck_service = RecheckService()
