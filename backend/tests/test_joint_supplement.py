"""联合补查单业务测试：批量分派、两类作业分离、改线接续、土样回填与复核。"""
from __future__ import annotations

import os
import sys
import tempfile

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def fresh_client():
    fd, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    old_db = os.environ.get("WORKBENCH_DB")
    os.environ["WORKBENCH_DB"] = path
    for mod in list(sys.modules):
        if mod.startswith("app"):
            del sys.modules[mod]
    from app.main import app
    client = TestClient(app)
    yield client
    if old_db is not None:
        os.environ["WORKBENCH_DB"] = old_db
    else:
        os.environ.pop("WORKBENCH_DB", None)
    try:
        os.unlink(path)
    except OSError:
        pass


def dispatch(client, **overrides):
    payload = {
        "路线": "北线",
        "胸径班组": "北线测量组",
        "土壤班组": "北线土壤班",
        "巡线人": "张巡查",
        "测点": [{"点位": "B3"}, {"点位": "B4"}, {"点位": "B5"}],
    }
    payload.update(overrides)
    response = client.post("/api/joint-supplement/dispatch", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True, body["message"]
    return body["entry"]


def act(client, order_id, action, **values):
    response = client.post(
        f"/api/joint-supplement/{order_id}/actions",
        json={"action": action, **values},
    )
    assert response.status_code == 200
    return response.json()


def ok(client, order_id, action, **values):
    body = act(client, order_id, action, **values)
    assert body["ok"] is True, body["message"]
    return body["entry"]


def review(client, order_id):
    response = client.get(f"/api/joint-supplement/{order_id}/review")
    assert response.status_code == 200
    return response.json()


def point_view(body, order_id, code):
    if body.get("id") == order_id and "复核明细" in body:
        details = body["复核明细"]
    else:
        order = body
        details = [
            {
                "点位": code,
                "胸径状态": next(
                    (p["status"] for p in order["trunk_points"] if p["point"] == code), None
                ),
                "土样状态": next(
                    (p["status"] for p in order["soil_points"] if p["point"] == code), None
                ),
            }
        ]
    return next(item for item in details if item["点位"] == code)


class TestDispatch:
    def test_dispatch_keeps_trunk_and_soil_points_separately(self, fresh_client):
        order = dispatch(fresh_client)
        assert [p["point"] for p in order["trunk_points"]] == ["B3", "B4", "B5"]
        assert [p["point"] for p in order["soil_points"]] == ["B3", "B4", "B5"]
        assert all(p["胸径CM"] is None for p in order["trunk_points"])
        assert all(p["补采位置"] for p in order["soil_points"])
        assert order["trunk_point_text"] == "B3、B4、B5"
        assert order["soil_point_text"] == "B3、B4、B5"

    def test_overview_still_reports_20_modules(self, fresh_client):
        dispatch(fresh_client)
        overview = fresh_client.get("/api/overview").json()
        assert len(overview["modules"]) == 20
        assert overview["cards"][0]["value"] == 20

    def test_duplicate_open_point_rejected(self, fresh_client):
        dispatch(fresh_client)
        response = fresh_client.post(
            "/api/joint-supplement/dispatch",
            json={
                "路线": "南线",
                "胸径班组": "南线测量组",
                "土壤班组": "南线土壤班",
                "测点": ["B4"],
            },
        )
        body = response.json()
        assert body["ok"] is False
        assert "未完成" in body["message"] and "B4" in body["message"]

    def test_dispatch_requires_both_teams(self, fresh_client):
        response = fresh_client.post(
            "/api/joint-supplement/dispatch",
            json={"路线": "北线", "胸径班组": "北线测量组", "测点": ["B3"]},
        )
        assert response.json()["ok"] is False


class TestEndpointCompat:
    def test_underscore_module_path_alias(self, fresh_client):
        """模块 key 用下划线时也能访问同一套联合补查接口。"""
        order = dispatch(fresh_client)
        assert fresh_client.get(
            f"/api/joint_supplement/{order['id']}/review"
        ).status_code == 200
        assert fresh_client.get("/api/joint_supplement/review").status_code == 200


class TestPointActions:
    def test_b3_result_cannot_be_used_for_b4(self, fresh_client):
        order = dispatch(fresh_client)
        ok(fresh_client, order["id"], "领取胸径复核", 测点="B3", 班组="北线测量组")
        # B4 还没领取，不能直接写 B4 的结果，也不能用 B3 的结果。
        assert act(
            fresh_client, order["id"], "提交胸径实测",
            测点="B4", 班组="北线测量组", 胸径CM="90",
        )["ok"] is False
        ok(fresh_client, order["id"], "提交胸径实测",
           测点="B3", 班组="北线测量组", 胸径CM="80")
        after = fresh_client.get(f"/api/joint-supplement/{order['id']}").json()
        b3 = next(p for p in after["trunk_points"] if p["point"] == "B3")
        b4 = next(p for p in after["trunk_points"] if p["point"] == "B4")
        assert b3["胸径CM"] == "80"
        assert b4["胸径CM"] is None
        assert b4["status"] == "待领取"

    def test_misselected_b5_can_exit_alone(self, fresh_client):
        order = dispatch(fresh_client)
        ok(fresh_client, order["id"], "退回胸径复核", 测点="B5", 说明="误选")
        after = fresh_client.get(f"/api/joint-supplement/{order['id']}").json()
        b5 = next(p for p in after["trunk_points"] if p["point"] == "B5")
        b4 = next(p for p in after["trunk_points"] if p["point"] == "B4")
        assert b5["status"] == "已退回"
        assert b4["status"] == "待领取"
        assert "B5" not in after["trunk_point_text"]
        assert "B4" in after["trunk_point_text"]

    def test_one_current_handler_per_type(self, fresh_client):
        order = dispatch(fresh_client)
        ok(fresh_client, order["id"], "领取胸径复核", 测点="B4", 班组="北线测量组")
        clash = act(fresh_client, order["id"], "领取胸径复核",
                    测点="B4", 班组="南线测量组")
        assert clash["ok"] is False
        # 土壤采样是另一类现场作业，仍可正常领取。
        assert ok(fresh_client, order["id"], "领取土壤采样",
                   测点="B4", 班组="北线土壤班")["id"] == order["id"]
        status = fresh_client.get(
            "/api/joint-supplement/point-status?point=B4&type=soil"
        ).json()
        assert status["最多一个当前班组"] is True

    def test_soil_receipt_and_backfill(self, fresh_client):
        order = dispatch(fresh_client)
        ok(fresh_client, order["id"], "领取土壤采样", 测点="B4", 班组="北线土壤班")
        ok(fresh_client, order["id"], "签收并回填土样",
           测点="B4", 班组="北线土壤班", 土样编号="S-B4", 检测结果="有机质 3.0%")
        ok(fresh_client, order["id"], "上传土样", 测点="B4", 班组="北线土壤班")
        after = fresh_client.get(f"/api/joint-supplement/{order['id']}").json()
        b4 = next(p for p in after["soil_points"] if p["point"] == "B4")
        assert b4["土样编号"] == "S-B4"
        assert b4["uploaded"] is True
        from app.store import store
        soil_rows = [
            row for row in store.rows("soil_test")
            if row.get("土样编号") == "S-B4"
        ]
        assert len(soil_rows) == 1

    def test_single_point_resend_does_not_reset_accepted_measurement(self, fresh_client):
        order = dispatch(fresh_client)
        # B3 胸径完整走完并验收
        ok(fresh_client, order["id"], "领取胸径复核", 测点="B3", 班组="北线测量组")
        ok(fresh_client, order["id"], "提交胸径实测",
           测点="B3", 班组="北线测量组", 胸径CM="81")
        ok(fresh_client, order["id"], "采用原胸径", 测点="B3", 班组="北线测量组")
        # B4 土样上传失败，单独补传
        ok(fresh_client, order["id"], "领取土壤采样", 测点="B4", 班组="北线土壤班")
        ok(fresh_client, order["id"], "签收并回填土样",
           测点="B4", 班组="北线土壤班", 土样编号="S-B4", 检测结果="有机质 2.9%")
        ok(fresh_client, order["id"], "标记上传失败", 测点="B4", 说明="网络中断")
        ok(fresh_client, order["id"], "补传土样", 测点="B4", 班组="北线土壤班")
        after = fresh_client.get(f"/api/joint-supplement/{order['id']}").json()
        b3 = next(p for p in after["trunk_points"] if p["point"] == "B3")
        assert b3["status"] == "已采用"
        assert b3["胸径CM"] == "81"
        from app.store import store
        trunk_rows = [
            row for row in store.rows("trunk_measure")
            if row.get("测点") == "B3" and row.get("补查单号") == order["单号"]
        ]
        assert len(trunk_rows) == 1
        assert trunk_rows[0]["status"] == "已复核"


class TestSampleCorrections:
    def test_backfilled_sample_can_be_resampled_at_correct_point(self, fresh_client):
        order = dispatch(fresh_client)
        ok(fresh_client, order["id"], "领取土壤采样", 测点="B4", 班组="北线土壤班")
        ok(fresh_client, order["id"], "签收并回填土样",
           测点="B4", 班组="北线土壤班", 土样编号="S-B4-WRONG",
           检测结果="临时结果", 采样点="北线 B4 西侧")
        restarted = ok(fresh_client, order["id"], "重新采集土样", 测点="B4")
        b4 = next(p for p in restarted["soil_points"] if p["point"] == "B4")
        assert b4["status"] == "已接单"
        assert b4["土样编号"] is None
        # B3 不受影响，仍是待领取。
        b3 = next(p for p in restarted["soil_points"] if p["point"] == "B3")
        assert b3["status"] == "待领取"
        ok(fresh_client, order["id"], "签收并回填土样",
           测点="B4", 班组="北线土壤班", 土样编号="S-B4-RIGHT",
           检测结果="有机质 2.9%", 采样点="南线 B4 东侧根区")
        b4 = next(
            p for p in fresh_client.get(f"/api/joint-supplement/{order['id']}").json()["soil_points"]
            if p["point"] == "B4"
        )
        assert b4["土样编号"] == "S-B4-RIGHT"
        assert b4["补采位置"] == "南线 B4 东侧根区"

    def test_uploaded_sample_cannot_be_resampled(self, fresh_client):
        order = dispatch(fresh_client)
        ok(fresh_client, order["id"], "领取土壤采样", 测点="B4", 班组="北线土壤班")
        ok(fresh_client, order["id"], "签收并回填土样",
           测点="B4", 班组="北线土壤班", 土样编号="S-B4", 检测结果="有机质 3.1%")
        ok(fresh_client, order["id"], "上传土样", 测点="B4", 班组="北线土壤班")
        response = act(fresh_client, order["id"], "重新采集土样", 测点="B4")
        assert response["ok"] is False

    def test_accepted_trunk_cannot_be_withdrawn(self, fresh_client):
        order = dispatch(fresh_client)
        ok(fresh_client, order["id"], "领取胸径复核", 测点="B3", 班组="北线测量组")
        ok(fresh_client, order["id"], "提交胸径实测",
           测点="B3", 班组="北线测量组", 胸径CM="80")
        ok(fresh_client, order["id"], "采用原胸径", 测点="B3", 班组="北线测量组")
        response = act(fresh_client, order["id"], "退回胸径复核", 测点="B3")
        assert response["ok"] is False


class TestTwoTeamsScenario:
    def test_north_and_south_each_submit_claim_and_result(self, fresh_client):
        """B4 从北线调到南线期间，两组人员分别领取并上报各自的现场结果。"""
        order = dispatch(fresh_client)
        # 北线领取 B4 胸径；南线先不介入。
        ok(fresh_client, order["id"], "领取胸径复核", 测点="B4", 班组="北线测量组")
        ok(fresh_client, order["id"], "提交胸径实测",
           测点="B4", 班组="北线测量组", 胸径CM="88.6")
        ok(fresh_client, order["id"], "采用本点胸径", 测点="B4", 班组="北线测量组")
        # 北线仍持整组领办；土壤 B4 移南线。
        ok(fresh_client, order["id"], "整组领办", 作业类型="土壤", 班组="北线土壤班")
        changed = fresh_client.post(
            f"/api/joint-supplement/{order['id']}/route-change",
            json={"测点": "B4", "作业类型": "土壤", "路线": "南线", "班组": "南线土壤班"},
        ).json()
        assert changed["ok"] is True, changed["message"]
        continuation_id = changed["entry"]["transfers"][0]["to_order"]
        # 南线独立接单并上报真实采样点结果。
        claimed = fresh_client.post(
            f"/api/joint-supplement/{continuation_id}/continue",
            json={"测点": "B4", "作业类型": "土壤", "班组": "南线土壤班", "路线": "南线"},
        ).json()
        assert claimed["ok"] is True, claimed["message"]
        filled = fresh_client.post(
            f"/api/joint-supplement/{continuation_id}/actions",
            json={"action": "签收并回填土样", "测点": "B4", "班组": "南线土壤班",
                  "土样编号": "S-B4-SOUTH", "检测结果": "有机质 2.6%",
                  "采样点": "南线 B4 东侧根区"},
        ).json()
        assert filled["ok"] is True, filled["message"]
        uploaded = fresh_client.post(
            f"/api/joint-supplement/{continuation_id}/actions",
            json={"action": "上传土样", "测点": "B4", "班组": "南线土壤班"},
        ).json()
        assert uploaded["ok"] is True, uploaded["message"]
        # 原单复核：B4 胸径与土样各自归属，B3 既有结果仍能查。
        snapshot = review(fresh_client, order["id"])
        b4 = next(p for p in snapshot["复核明细"] if p["点位"] == "B4")
        assert b4["胸径CM"] == "88.6"
        assert b4["胸径已采用"] is True
        assert b4["土样编号"] == "S-B4-SOUTH"
        assert b4["土样是否跨线"] is True
        assert b4["复核已完整"] is True
        b3 = next(p for p in snapshot["复核明细"] if p["点位"] == "B3")
        assert b3["土样所在单"] == order["单号"]
        assert b3["胸径状态"] == "待领取"

    def test_north_does_not_resubmit_same_sample(self, fresh_client):
        order = dispatch(fresh_client)
        ok(fresh_client, order["id"], "领取土壤采样", 测点="B4", 班组="北线土壤班")
        ok(fresh_client, order["id"], "签收并回填土样",
           测点="B4", 班组="北线土壤班", 土样编号="S-SHARED", 检测结果="有机质 3.0%")
        # 同一批的 B3 不能用同一次土样冒名提交。
        ok(fresh_client, order["id"], "领取土壤采样", 测点="B3", 班组="北线土壤班")
        clash = act(fresh_client, order["id"], "签收并回填土样",
                    测点="B3", 班组="北线土壤班", 土样编号="S-SHARED",
                    检测结果="有机质 3.0%")
        assert clash["ok"] is False
        assert "S-SHARED" in clash["message"]

    def test_review_list_shows_b4_arrived_and_b3_queryable(self, fresh_client):
        order = dispatch(fresh_client)
        # B3 先做完两类，B4 胸径完成、土样转南线后到达。
        ok(fresh_client, order["id"], "领取胸径复核", 测点="B3", 班组="北线测量组")
        ok(fresh_client, order["id"], "提交胸径实测",
           测点="B3", 班组="北线测量组", 胸径CM="79")
        ok(fresh_client, order["id"], "采用本点胸径", 测点="B3", 班组="北线测量组")
        ok(fresh_client, order["id"], "领取土壤采样", 测点="B3", 班组="北线土壤班")
        ok(fresh_client, order["id"], "签收并回填土样",
           测点="B3", 班组="北线土壤班", 土样编号="S-B3", 检测结果="有机质 3.2%")
        ok(fresh_client, order["id"], "上传土样", 测点="B3", 班组="北线土壤班")
        ok(fresh_client, order["id"], "领取胸径复核", 测点="B4", 班组="北线测量组")
        ok(fresh_client, order["id"], "提交胸径实测",
           测点="B4", 班组="北线测量组", 胸径CM="88.6")
        ok(fresh_client, order["id"], "采用本点胸径", 测点="B4", 班组="北线测量组")
        changed = fresh_client.post(
            f"/api/joint-supplement/{order['id']}/route-change",
            json={"测点": "B4", "作业类型": "土壤", "路线": "南线", "班组": "南线土壤班"},
        ).json()["entry"]
        continuation_id = changed["transfers"][0]["to_order"]
        fresh_client.post(
            f"/api/joint-supplement/{continuation_id}/continue",
            json={"测点": "B4", "作业类型": "土壤", "班组": "南线土壤班", "路线": "南线"},
        )
        fresh_client.post(
            f"/api/joint-supplement/{continuation_id}/actions",
            json={"action": "签收并回填土样", "测点": "B4", "班组": "南线土壤班",
                  "土样编号": "S-B4", "检测结果": "有机质 2.4%"},
        )
        fresh_client.post(
            f"/api/joint-supplement/{continuation_id}/actions",
            json={"action": "上传土样", "测点": "B4", "班组": "南线土壤班"},
        )
        latest = fresh_client
        rows = latest.get("/api/joint-supplement/review").json()["items"]
        row = next(item for item in rows if item["id"] == order["id"])
        assert row["土样是否到达"]["B4"] is True
        assert next(p for p in row["复核明细"] if p["点位"] == "B3")["胸径CM"] == "79"


class TestRouteChange:
    def test_claimed_trunk_stays_north_while_soil_moves_south(self, fresh_client):
        order = dispatch(fresh_client)
        ok(fresh_client, order["id"], "领取胸径复核", 测点="B4", 班组="北线测量组")
        response = fresh_client.post(
            f"/api/joint-supplement/{order['id']}/route-change",
            json={"测点": "B4", "作业类型": "土壤", "路线": "南线",
                  "班组": "南线土壤班", "补采位置": "南线 B4 东侧根区"},
        )
        body = response.json()
        assert body["ok"] is True, body["message"]
        after = body["entry"]
        trunk_b4 = next(p for p in after["trunk_points"] if p["point"] == "B4")
        soil_b4 = next(p for p in after["soil_points"] if p["point"] == "B4")
        assert trunk_b4["status"] == "已接单"
        assert trunk_b4["current_handler"] == "北线测量组"
        assert trunk_b4["route"] == "北线"
        assert soil_b4["status"] == "已转线"
        assert soil_b4["current_handler"] is None
        transfer = after["transfers"][0]
        assert transfer["to_route"] == "南线"
        assert transfer["to_order_no"].startswith(order["单号"])

    def test_south_team_continues_soil_and_backfills_real_sample(self, fresh_client):
        order = dispatch(fresh_client)
        ok(fresh_client, order["id"], "领取胸径复核", 测点="B4", 班组="北线测量组")
        change = fresh_client.post(
            f"/api/joint-supplement/{order['id']}/route-change",
            json={"测点": "B4", "作业类型": "土壤", "路线": "南线",
                  "班组": "南线土壤班", "补采位置": "南线 B4 东侧根区"},
        ).json()["entry"]
        continuation_id = change["transfers"][0]["to_order"]
        cont = fresh_client.post(
            f"/api/joint-supplement/{continuation_id}/continue",
            json={"测点": "B4", "作业类型": "土壤", "班组": "南线土壤班", "路线": "南线"},
        ).json()
        assert cont["ok"] is True, cont["message"]
        ok(fresh_client, continuation_id, "签收并回填土样",
           测点="B4", 班组="南线土壤班", 土样编号="S-B4-SOUTH",
           检测结果="有机质 2.6%", 采样点="南线 B4 东侧根区")
        ok(fresh_client, continuation_id, "上传土样", 测点="B4", 班组="南线土壤班")

        # 北线继续完成 B4 胸径并在原单上正式采用
        ok(fresh_client, order["id"], "提交胸径实测",
           测点="B4", 班组="北线测量组", 胸径CM="88.6")
        ok(fresh_client, order["id"], "采用原胸径", 测点="B4", 班组="北线测量组")

        snapshot = review(fresh_client, order["id"])
        b4 = point_view(snapshot, order["id"], "B4")
        assert b4["胸径CM"] == "88.6"
        assert b4["胸径状态"] == "已采用"
        assert b4["土样是否到达"] is True
        assert b4["土样是否跨线"] is True
        assert b4["复核已完整"] is True

    def test_finished_trunk_is_not_reset_by_route_change(self, fresh_client):
        order = dispatch(fresh_client)
        ok(fresh_client, order["id"], "领取胸径复核", 测点="B4", 班组="北线测量组")
        ok(fresh_client, order["id"], "提交胸径实测",
           测点="B4", 班组="北线测量组", 胸径CM="88")
        response = fresh_client.post(
            f"/api/joint-supplement/{order['id']}/route-change",
            json={"测点": "B4", "作业类型": "胸径", "路线": "南线", "班组": "南线测量组"},
        ).json()
        assert response["ok"] is False
        assert "已完成" in response["message"]
        after = fresh_client.get(f"/api/joint-supplement/{order['id']}").json()
        b4 = next(p for p in after["trunk_points"] if p["point"] == "B4")
        assert b4["胸径CM"] == "88"
        assert b4["status"] == "已完成"

    def test_group_claim_released_by_route_change(self, fresh_client):
        order = dispatch(fresh_client)
        claim = act(fresh_client, order["id"], "整组领办", 作业类型="土壤", 班组="北线土壤班")
        assert claim["ok"] is True
        response = fresh_client.post(
            f"/api/joint-supplement/{order['id']}/route-change",
            json={"测点": "B4", "作业类型": "土壤", "路线": "南线", "班组": "南线土壤班"},
        ).json()
        assert response["ok"] is True
        transfer = response["entry"]["transfers"][0]
        assert transfer["released_handler"] == "北线土壤班"
        after = fresh_client.get(f"/api/joint-supplement/{order['id']}").json()
        b3 = next(p for p in after["soil_points"] if p["point"] == "B3")
        b5 = next(p for p in after["soil_points"] if p["point"] == "B5")
        assert b3["current_handler"] == "北线土壤班"
        assert b5["current_handler"] == "北线土壤班"


class TestPerPointAcceptance:
    def test_accept_measured_trunk_on_original_order_before_others(self, fresh_client):
        order = dispatch(fresh_client)
        ok(fresh_client, order["id"], "领取胸径复核", 测点="B4", 班组="北线测量组")
        ok(fresh_client, order["id"], "提交胸径实测",
           测点="B4", 班组="北线测量组", 胸径CM="88.6")
        accepted = ok(fresh_client, order["id"], "采用本点胸径",
                      测点="B4", 班组="北线测量组")
        b4 = next(p for p in accepted["trunk_points"] if p["point"] == "B4")
        assert b4["status"] == "已采用"
        assert b4["accepted"] is True
        assert b4["adopted"] is True
        from app.store import store
        record = next(
            row for row in store.rows("trunk_measure")
            if row.get("补查单号") == order["单号"] and row.get("测点") == "B4"
        )
        assert record["status"] == "已复核"
        # 其他测点保持原状
        b3 = next(p for p in accepted["trunk_points"] if p["point"] == "B3")
        assert b3["status"] == "待领取"
        assert b3.get("accepted") is not True

    def test_accept_point_requires_finished_work(self, fresh_client):
        order = dispatch(fresh_client)
        response = act(fresh_client, order["id"], "采用本点胸径", 测点="B3")
        assert response["ok"] is False

    def test_accepted_trunk_survives_soil_route_change(self, fresh_client):
        order = dispatch(fresh_client)
        ok(fresh_client, order["id"], "领取胸径复核", 测点="B4", 班组="北线测量组")
        ok(fresh_client, order["id"], "提交胸径实测",
           测点="B4", 班组="北线测量组", 胸径CM="88.6")
        ok(fresh_client, order["id"], "采用本点胸径", 测点="B4", 班组="北线测量组")
        changed = fresh_client.post(
            f"/api/joint-supplement/{order['id']}/route-change",
            json={"测点": "B4", "作业类型": "土壤", "路线": "南线", "班组": "南线土壤班"},
        ).json()
        assert changed["ok"] is True, changed["message"]
        b4 = next(p for p in changed["entry"]["trunk_points"] if p["point"] == "B4")
        assert b4["status"] == "已采用"
        assert b4["accepted"] is True
        assert b4["胸径CM"] == "88.6"
        assert changed["entry"]["transfers"][0]["released_handler"] is None


class TestReview:
    def test_review_reports_b3_kept_and_b4_arrived(self, fresh_client):
        order = dispatch(fresh_client)
        # B3 两类都完成
        ok(fresh_client, order["id"], "领取胸径复核", 测点="B3", 班组="北线测量组")
        ok(fresh_client, order["id"], "提交胸径实测",
           测点="B3", 班组="北线测量组", 胸径CM="79")
        ok(fresh_client, order["id"], "采用原胸径", 测点="B3", 班组="北线测量组")
        ok(fresh_client, order["id"], "领取土壤采样", 测点="B3", 班组="北线土壤班")
        ok(fresh_client, order["id"], "签收并回填土样",
           测点="B3", 班组="北线土壤班", 土样编号="S-B3", 检测结果="有机质 3.2%")
        ok(fresh_client, order["id"], "上传土样", 测点="B3", 班组="北线土壤班")

        snapshot = review(fresh_client, order["id"])
        b3 = point_view(snapshot, order["id"], "B3")
        assert b3["复核已完整"] is True
        assert b3["胸径CM"] == "79"
        assert b3["土样是否到达"] is True
        assert snapshot["复核已完整点位"] == ["B3"]
        assert snapshot["既有结果可查"]["B3"]["胸径CM"] == "79"

    def test_review_before_soil_arrives(self, fresh_client):
        order = dispatch(fresh_client)
        ok(fresh_client, order["id"], "领取胸径复核", 测点="B4", 班组="北线测量组")
        ok(fresh_client, order["id"], "提交胸径实测",
           测点="B4", 班组="北线测量组", 胸径CM="88.6")
        ok(fresh_client, order["id"], "采用原胸径", 测点="B4", 班组="北线测量组")
        snapshot = review(fresh_client, order["id"])
        b4 = point_view(snapshot, order["id"], "B4")
        assert b4["胸径状态"] == "已采用"
        assert b4["土样是否到达"] is False
        assert b4["复核已完整"] is False

    def test_review_list_endpoint(self, fresh_client):
        dispatch(fresh_client)
        response = fresh_client.get("/api/joint-supplement/review")
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 1
        assert body["items"][0]["单号"].startswith("JOIN-")


class TestOrderLevel:
    def test_accept_requires_both_types_complete(self, fresh_client):
        order = dispatch(fresh_client)
        response = act(fresh_client, order["id"], "验收补查单")
        assert response["ok"] is False

    def test_accept_trunk_type_independently(self, fresh_client):
        order = dispatch(fresh_client, 测点=[{"点位": "B4"}])
        ok(fresh_client, order["id"], "领取胸径复核", 测点="B4", 班组="北线测量组")
        ok(fresh_client, order["id"], "提交胸径实测",
           测点="B4", 班组="北线测量组", 胸径CM="88")
        ok(fresh_client, order["id"], "采用原胸径", 测点="B4", 班组="北线测量组")
        accepted = ok(fresh_client, order["id"], "验收胸径复核", 班组="北线测量组")
        assert accepted["accepted_types"]["trunk"] == "北线测量组"
        # 土壤仍可继续领取和回填
        ok(fresh_client, order["id"], "领取土壤采样", 测点="B4", 班组="北线土壤班")
        ok(fresh_client, order["id"], "签收并回填土样",
           测点="B4", 班组="北线土壤班", 土样编号="S-B4", 检测结果="有机质 3.1%")
        ok(fresh_client, order["id"], "上传土样", 测点="B4", 班组="北线土壤班")
        final = fresh_client.get(f"/api/joint-supplement/{order['id']}").json()
        assert final["status"] == "已验收"

    def test_point_status_across_orders(self, fresh_client):
        order = dispatch(fresh_client)
        ok(fresh_client, order["id"], "领取胸径复核", 测点="B4", 班组="北线测量组")
        status = fresh_client.get(
            "/api/joint-supplement/point-status?point=B4&type=trunk"
        ).json()
        assert status["最多一个当前班组"] is True
        assert status["当前负责班组"] == ["北线测量组"]
        assert status["可接续"] is True

    def test_unknown_order_404(self, fresh_client):
        assert fresh_client.get("/api/joint-supplement/999").status_code == 404
        assert fresh_client.get("/api/joint-supplement/999/review").status_code == 404

    def test_rejected_action_is_reported(self, fresh_client):
        order = dispatch(fresh_client)
        response = act(fresh_client, order["id"], "领取胸径复核", 测点="B9", 班组="北线测量组")
        assert response["ok"] is False
        assert "B9" in response["message"]
