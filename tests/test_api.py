def test_index_and_static(client):
    r = client.get("/")
    assert r.status_code == 200 and "Fix Master" in r.text
    for p in ("main", "viewport", "dock", "agent", "settings", "ws", "util"):
        assert client.get(f"/static/js/{p}.js").status_code == 200
    assert client.get("/static/css/style.css").status_code == 200


def test_config_endpoints(client):
    c = client.get("/api/config").json()
    assert c["llm"]["provider"] == "deepseek" and c["llm"]["api_key"] == ""
    r = client.put("/api/config", json={"llm": {"api_key": "sk-abcdef123456", "model": "deepseek-reasoner"}})
    assert r.status_code == 200
    m = client.get("/api/config").json()
    assert "abcdef" not in str(m) and m["llm"]["api_key_set"] and m["llm"]["model"] == "deepseek-reasoner"
    assert client.put("/api/config", json={"pi": {"mode": "nope"}}).status_code == 422
    assert client.get("/api/presets").json()[0]["id"] == "deepseek"
    assert client.post("/api/config/test-vision").json()["ok"] is False  # 主模型无视觉且未启用助手


def test_status_and_frames(client):
    s = client.get("/api/kvm/status").json()
    assert s["is_mock"] and s["status"]["connected"] and s["status"]["udc_state"] == "configured"
    j = client.get("/api/kvm/frame.jpg")
    assert j.status_code == 200 and j.content[:2] == b"\xff\xd8" and len(j.content) > 1000
    p = client.get("/api/kvm/frame.png")
    assert p.status_code == 200 and p.content[:4] == b"\x89PNG"
    assert client.post("/api/kvm/mock-scene", json={"scene": "arcade_game"}).status_code == 200
    assert client.post("/api/kvm/mock-scene", json={"scene": "nope"}).status_code == 422
    assert client.get("/api/kvm/status").json()["frame"]["scene"] == "arcade_game"


def test_input_and_hardware(client):
    assert client.post("/api/kvm/input/key", json={"key": "DELETE"}).json()["ok"]
    assert client.post("/api/kvm/input/key", json={"key": "a;b"}).status_code == 422
    assert client.post("/api/kvm/input/combo", json={"keys": ["CTRL", "ALT", "T"]}).json()["ok"]
    assert client.post("/api/kvm/input/type", json={"text": "hi", "press_enter": True}).json()["ok"]
    assert client.post("/api/kvm/input/mouse", json={"action": "click", "x": 10, "y": 20}).json()["ok"]
    assert client.post("/api/kvm/input/mouse", json={"action": "relative", "dx": 15, "dy": -10}).json()["ok"]
    assert client.post("/api/kvm/input/mouse", json={"action": "scroll", "amount": 2}).json()["ok"]
    assert client.post("/api/kvm/input/gamepad", json={"buttons": 1, "lx": 16000, "ly": -32767}).json()["ok"]
    assert client.post("/api/kvm/input/gamepad", json={"release": True}).json()["ok"]
    assert client.post("/api/kvm/input/mouse", json={"action": "move"}).status_code == 422
    r = client.post("/api/kvm/input/secret-type", json={"secret": "TopSecret-9", "press_enter": False})
    assert r.json()["ok"] and "TopSecret" not in r.text
    assert client.post("/api/kvm/profile", json={"profile": "boot-ubuntu"}).json()["ok"]
    assert client.get("/api/kvm/status").json()["status"]["profile"] == "boot-ubuntu"
    assert client.post("/api/kvm/profile", json={"profile": "bad"}).status_code == 422
    assert client.post("/api/kvm/ami-usb", json={"enable": True}).json()["ok"]
    assert client.get("/api/kvm/status").json()["status"]["ami_minimal_usb"] is True
    assert client.post("/api/kvm/edid-720p", json={"enable": True}).json()["ok"]
    assert client.post("/api/kvm/boot-entry", json={"key": "DELETE"}).json()["ok"]
    assert client.post("/api/kvm/diagnostic", json={"command_id": "pi_health"}).json()["ok"]
    assert client.post("/api/kvm/diagnostic", json={"command_id": "rm"}).status_code == 400
    assert client.post("/api/kvm/live-tap/click", json={"x": 5, "y": 5}).json()["ok"]


def test_snapshots(client):
    name = client.post("/api/kvm/snapshot", json={"note": "bios 页"}).json()["name"]
    assert name.startswith("snap-") and name.endswith(".jpg")
    assert name in [s["name"] for s in client.get("/api/kvm/snapshots").json()]
    assert client.get(f"/api/kvm/snapshots/{name}").content[:2] == b"\xff\xd8"
    assert client.get("/api/kvm/snapshots/..%2Fconfig.json").status_code in (400, 404)
    client.delete(f"/api/kvm/snapshots/{name}")
    assert name not in [s["name"] for s in client.get("/api/kvm/snapshots").json()]


def test_macros_and_estop(client):
    ms = client.get("/api/macros").json()
    assert len(ms) == 4
    new = {"id": "t1", "name": "测试宏", "category": "gaming", "loop_count": 0,
           "steps": [{"action": "key_press", "value": "W"}, {"action": "sleep", "duration_ms": 50}]}
    assert client.post("/api/macros", json=new).json()["ok"]
    assert len(client.get("/api/macros").json()) == 5
    assert client.post("/api/macros/t1/run").json()["ok"]  # 无限循环
    assert client.post("/api/macros/t1/run").status_code == 400  # 已在运行
    assert client.post("/api/estop").json()["ok"]
    import time
    time.sleep(0.2)
    assert client.get("/api/kvm/status").json()["macro"]["running"] is False
    assert client.post("/api/macros/zzz/run").status_code == 400
    client.delete("/api/macros/t1")
    assert len(client.get("/api/macros").json()) == 4


def test_ws_control(client):
    with client.websocket_connect("/ws/control") as ws:
        assert ws.receive_json()["type"] == "status_update"
        ws.send_json({"type": "key_press", "key": "DELETE"})
        for _ in range(10):
            m = ws.receive_json()
            if m["type"] == "action_overlay":
                assert m["kind"] == "key" and m["label"] == "DELETE"
                break
        else:
            raise AssertionError("no overlay event")
        ws.send_json({"type": "mouse_click", "x": 100, "y": 100})
        for _ in range(10):
            m = ws.receive_json()
            if m["type"] == "action_overlay" and m["kind"] == "click":
                assert (m["x"], m["y"]) == (100, 100) and m["ok"] is True
                break
        else:
            raise AssertionError("no click overlay")
        # 失败的鼠标动作应返回 error 事件给前端，不再静默吞掉
        from workbench.kvm.base import ActionResult
        orig_click = client.app.state.manager.backend.mouse_click

        async def fail_click(*a, **kw):
            return ActionResult(ok=False, message="模拟 HID 失败")
        client.app.state.manager.backend.mouse_click = fail_click
        try:
            ws.send_json({"type": "mouse_click", "x": 50, "y": 50})
            got_err = False
            for _ in range(10):
                m = ws.receive_json()
                if m["type"] == "error" and "模拟 HID 失败" in m["message"]:
                    got_err = True
                    break
            assert got_err
        finally:
            client.app.state.manager.backend.mouse_click = orig_click


def test_agent_endpoints(client):
    assert client.get("/api/agent/state").json()["state"] == "idle"
    with client.websocket_connect("/ws/agent") as ws:
        assert ws.receive_json()["type"] == "sync"
        assert client.post("/api/agent/chat", json={"message": "hi"}).json()["ok"]
        seen = []
        for _ in range(20):
            m = ws.receive_json()
            seen.append(m["type"])
            if m["type"] == "done":
                break
        assert "error" in seen and seen[-1] == "done"  # 未配置 API Key
    assert client.post("/api/agent/approve/nope", json={"approved": True}).status_code == 404
    assert client.post("/api/agent/reset").json()["ok"]
    assert client.post("/api/agent/chat", json={"message": ""}).status_code == 422
