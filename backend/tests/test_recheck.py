"""虫霉复查失败恢复场景测试（服务层，使用独立临时库）。

覆盖任务约束：
- A1 凭独立实测单独办结；A2 旧阴性迟到且不满足条件，不能代替本轮补测。
- 两组分别领取 A2 补测设备；第一组离线上报开始，第二组经环境监控提交接替。
- 同柜同轮不能同时有两张可执行采样委托（交接冻结期全部不可执行）。
- 联网核对旧/替换凭证的后续操作，旧凭证作废、替换凭证生效，最后只有一份有效复检。
- 原实测按原编号留存，已办结记录不被替换。
"""
from __future__ import annotations

import os
import tempfile
import uuid

import pytest

_TMP = tempfile.mkdtemp(prefix="recheck-test-")
os.environ["WORKBENCH_DB"] = os.path.join(_TMP, f"test-{uuid.uuid4().hex}.sqlite3")

from app.services.pest_control import PestControlService  # noqa: E402
from app.services.recheck import (  # noqa: E402
    OBS_SOURCE_LEGACY,
    OBS_SOURCE_NEW,
    RecheckError,
    recheck_service,
)
from app.store import store  # noqa: E402

A1_ID = 6
A2_ID = 7

pest = PestControlService()


def _find(entry_id: int) -> dict:
    return store.find("pest_control", entry_id)


def test_seed_points_are_open_in_recheck_round():
    a1 = _find(A1_ID)
    a2 = _find(A2_ID)
    assert a1["点位编号"] == "A1" and a1["复查轮次"] == 1
    assert a2["点位编号"] == "A2" and a2["复查轮次"] == 1
    assert a1["有效区间起"] == "2026-11-18" and a1["有效区间止"] == "2026-12-18"
    dashboard = recheck_service.dashboard()
    assert dashboard["total"] == 2
    by_point = {p["点位编号"]: p for p in dashboard["points"]}
    assert by_point["A1"]["可执行凭证"] == []


def test_handling_action_initializes_recheck_round_for_existing_record():
    """原有防治记录走完「处理完成」进入需复查时，自动开启第 1 轮复查上下文。"""
    entry, message = pest.run_action(2, "处理完成")
    assert message.endswith("处理完成")
    assert entry["status"] == "需复查"
    assert entry["复查轮次"] == 1
    assert entry["点位编号"] == "P2"
    assert entry["有效区间起"] and entry["有效区间止"]
    assert entry["复检凭证"] == [] and entry["观察记录"] == []


def test_a1_independent_measure_closes_alone():
    # 环境监控为 A1 签发凭证
    view = recheck_service.issue_voucher(A1_ID, team="巡查一组", device="拉曼光谱仪R1")
    rc = view["凭证"][0]["编号"]
    assert rc == "RC-0001"
    assert view["可执行凭证"] == [rc]

    # 一条独立实测（补测采样、落在处理后的有效区间内）
    view = recheck_service.register_observation(
        A1_ID, source=OBS_SOURCE_NEW, observed_on="2026-12-01",
        result="未检出虫霉活动迹象，阴性", observer="钱进", voucher_id=rc,
    )
    obs = view["观察"][0]
    assert obs["编号"] == "OB-0001" and obs["有效"] is True
    assert obs["凭证编号"] == rc and obs["出处"] == OBS_SOURCE_NEW

    # A1 独立办结，不影响 A2
    view = recheck_service.close_point(A1_ID, operator="王强", conclusion="A1复查合格")
    assert view["已办结"] is True
    assert view["状态"] == "复查办结"
    assert view["复查结论"]["依据观察"] == "OB-0001"
    assert _find(A1_ID)["pending"] is False
    a2 = recheck_service.get_point(A2_ID)
    assert a2["已办结"] is False and a2["状态"] == "需复查"

    # 已办结记录封存：不能再签发凭证或补观察
    with pytest.raises(RecheckError, match="已复查办结"):
        recheck_service.issue_voucher(A1_ID, team="巡查二组", device="备用设备X")
    with pytest.raises(RecheckError, match="已复查办结"):
        recheck_service.register_observation(
            A1_ID, source=OBS_SOURCE_NEW, observed_on="2026-12-02",
            result="复测", observer="x", voucher_id=rc,
        )


def test_a2_legacy_negative_is_kept_but_invalid():
    # 第一组领取 A2 补测设备（凭证 RC-0002）
    view = recheck_service.issue_voucher(A2_ID, team="巡查一组", device="拉曼光谱仪R1")
    rc1 = next(v["编号"] for v in view["凭证"] if v["巡查组"] == "巡查一组")
    assert rc1 == "RC-0002"

    # 临柜旧阴性迟到：日期早于处理后的有效区间起点，留存但判无效
    view = recheck_service.register_observation(
        A2_ID, source=OBS_SOURCE_LEGACY, observed_on="2026-11-10",
        result="历史巡检阴性", observer="临柜存档",
    )
    legacy = view["观察"][0]
    assert legacy["出处"] == OBS_SOURCE_LEGACY
    assert legacy["有效"] is False
    assert "不满足本次复查条件" in legacy["无效原因"]
    assert legacy["凭证编号"] is None

    # 旧阴性不能直接代替：无有效观察时办结被拒绝
    with pytest.raises(RecheckError, match="缺少本轮有效补测观察"):
        recheck_service.close_point(A2_ID, operator="王强", conclusion="误办结")
    # 旧观察按原编号留存，未被替换
    assert _find(A2_ID)["观察记录"][0]["编号"] == legacy["编号"]


def test_same_cabinet_same_round_rejects_second_executable_voucher():
    # 已有一张可执行凭证时，不能再签第二张
    with pytest.raises(RecheckError, match="同柜同轮不能同时存在两张可执行采样委托"):
        recheck_service.issue_voucher(A2_ID, team="巡查二组", device="恒温恒湿箱H2")


def test_a2_first_team_offline_start_then_second_team_handover():
    rc1 = "RC-0002"
    # 第一组到柜边但没有联网：离线上报开始
    view = recheck_service.start_offline(A2_ID, rc1, team="巡查一组", report_time="2026-12-03T09:20:00")
    v1 = next(v for v in view["凭证"] if v["编号"] == rc1)
    assert v1["状态"] == "已开始" and v1["离线"] is True
    assert v1["can_start"] is True  # 仍是当前可执行委托

    # 环境监控提交第二组接替请求（同馆合格替代设备）
    view = recheck_service.request_handover(
        A2_ID, rc1, successor_team="巡查二组", replacement_device="恒温恒湿箱H2",
        operator="王强",
    )
    v1 = next(v for v in view["凭证"] if v["编号"] == rc1)
    rc2 = next(v["编号"] for v in view["凭证"] if v.get("接替自") == rc1)
    assert v1["状态"] == "待交接"
    assert rc2 == "RC-0003"
    voucher2 = next(v for v in view["凭证"] if v["编号"] == rc2)
    assert voucher2["状态"] == "待交接" and voucher2["接替自"] == rc1
    # 冻结期：同柜同轮没有任何可执行委托
    assert view["可执行凭证"] == []
    assert all(v["can_start"] is False for v in view["凭证"])

    # 冻结期两张凭证都不能提交采样
    with pytest.raises(RecheckError, match="不是可执行采样委托"):
        recheck_service.register_observation(
            A2_ID, source=OBS_SOURCE_NEW, observed_on="2026-12-03",
            result="冻结期采样", observer="一组", voucher_id=rc1,
        )
    with pytest.raises(RecheckError, match="不是可执行采样委托"):
        recheck_service.register_observation(
            A2_ID, source=OBS_SOURCE_NEW, observed_on="2026-12-03",
            result="冻结期采样", observer="二组", voucher_id=rc2,
        )
    # 不能重复提交接替请求（旧凭证已冻结在待交接，先被状态守卫拦截）
    with pytest.raises(RecheckError, match="不能发起接替|已存在接替请求"):
        recheck_service.request_handover(
            A2_ID, rc1, successor_team="巡查三组", replacement_device="设备Z",
        )


def test_reconcile_after_reconnect_then_single_effective_recheck():
    rc1, rc2 = "RC-0002", "RC-0003"
    # 恢复联网前核对：旧凭证无实际采样
    pre = recheck_service.reconcile(A2_ID)
    old = next(v for v in pre["凭证核对"] if v["编号"] == rc1)
    new = next(v for v in pre["凭证核对"] if v["编号"] == rc2)
    assert old["实际采样数"] == 0
    assert "交接冻结" in old["后续操作"]
    assert "交接冻结" in new["后续操作"]
    assert pre["可执行凭证数"] == 0

    # 联网核对通过：旧凭证作废，替换凭证成为唯一可执行委托
    view = recheck_service.confirm_handover(A2_ID, rc1)
    v1 = next(v for v in view["凭证"] if v["编号"] == rc1)
    v2 = next(v for v in view["凭证"] if v["编号"] == rc2)
    assert v1["状态"] == "已作废" and v2["状态"] == "已领取"
    assert view["可执行凭证"] == [rc2]

    # 旧凭证作废后不得再提交采样，只能由替换凭证补测
    with pytest.raises(RecheckError, match="不是可执行采样委托"):
        recheck_service.register_observation(
            A2_ID, source=OBS_SOURCE_NEW, observed_on="2026-12-04",
            result="旧凭证采样", observer="一组", voucher_id=rc1,
        )
    # 二组用合格替代设备完成实际取证（出处可区分：补测采样挂 RC-0003）
    view = recheck_service.register_observation(
        A2_ID, source=OBS_SOURCE_NEW, observed_on="2026-12-04",
        result="替代设备补测阴性，未见虫霉", observer="孙丽",
        voucher_id=rc2, device="恒温恒湿箱H2",
    )
    new_obs = next(o for o in view["观察"] if o["出处"] == OBS_SOURCE_NEW)
    assert new_obs["有效"] is True and new_obs["凭证编号"] == rc2

    # 区间外补测无效
    bad = recheck_service.register_observation(
        A2_ID, source=OBS_SOURCE_NEW, observed_on="2026-12-20",
        result="超出有效区间", observer="孙丽", voucher_id=rc2,
    )
    assert bad["观察"][-1]["有效"] is False
    assert "有效区间" in bad["观察"][-1]["无效原因"]

    # 办结：最后只有一份有效复检
    view = recheck_service.close_point(A2_ID, operator="王强", conclusion="A2补测复查合格")
    assert view["已办结"] is True
    final = recheck_service.reconcile(A2_ID)
    assert final["已办结"] is True
    assert final["有效观察数"] == 1
    assert final["可执行凭证数"] == 0
    assert final["有效复检编号"] == new_obs["编号"]
    # 旧阴性仍可区分、按原编号留存，没有被换掉
    entry = _find(A2_ID)
    sources = {o["编号"]: o["出处"] for o in entry["观察记录"]}
    assert sources[next(k for k in sources if sources[k] == OBS_SOURCE_LEGACY)] == OBS_SOURCE_LEGACY
    assert entry["复查结论"]["依据凭证"] == rc2


def test_handover_blocked_when_old_voucher_already_sampled():
    """旧凭证若已提交实际采样，则不能作废换组，须由原巡查组继续完成。"""
    # 用 P2（id=2，已在前面进入需复查）构造：签发 → 开始 → 采样 → 再申请交接
    view = recheck_service.issue_voucher(2, team="巡查一组", device="设备R9")
    rc = view["凭证"][0]["编号"]
    recheck_service.start_offline(2, rc, team="巡查一组")
    recheck_service.register_observation(
        2, source=OBS_SOURCE_NEW, observed_on="2026-12-02",
        result="已完成采样", observer="一组", voucher_id=rc, online=False,
    )
    view = recheck_service.request_handover(
        2, rc, successor_team="巡查二组", replacement_device="设备H9",
    )
    rc_new = next(v["编号"] for v in view["凭证"] if v.get("接替自") == rc)
    with pytest.raises(RecheckError, match="已提交实际采样"):
        recheck_service.confirm_handover(2, rc)
    # 已发生的实测按原编号留存，且仍挂在旧凭证下
    entry = _find(2)
    old = next(v for v in entry["复检凭证"] if v["编号"] == rc)
    assert old["实际采样"] and entry["观察记录"][0]["编号"] == old["实际采样"][0]
    # 替换凭证仍冻结，不能执行
    assert all(
        v["状态"] == "待交接" for v in entry["复检凭证"]
        if v["编号"] in (rc, rc_new)
    )


def test_voucher_requires_qualified_team_and_device():
    with pytest.raises(RecheckError, match="巡查组与补测设备为必填项"):
        recheck_service.issue_voucher(2, team="", device="设备X")


def test_unknown_point_rejected():
    with pytest.raises(RecheckError, match="尚未进入需复查流程"):
        recheck_service.issue_voucher(1, team="巡查一组", device="设备X")
    with pytest.raises(RecheckError, match="不存在或已归档"):
        recheck_service.get_point(999)
