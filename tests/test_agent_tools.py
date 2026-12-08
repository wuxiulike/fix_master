import asyncio

from workbench.agent.engine import AgentEngine
from workbench.agent.tools import is_high_risk
from workbench.config import ConfigStore
from workbench.kvm.manager import KVMManager


def make(tmp_path, **cfg):
    store = ConfigStore(tmp_path)
    store.update({"llm": {"api_key": "sk-test-key-12345"}, "safety": {"action_settle_ms": 0}, **cfg})
    mgr = KVMManager(store)
    return store, mgr, AgentEngine(mgr, store)


def scripted(eng, script):
    async def fake():
        item = script.pop(0)
        if callable(item):
            return await item()
        return item
    eng._call_llm = fake


def call(cid, name, args):
    import json
    return {"id": cid, "name": name, "arguments": json.dumps(args)}


def test_risk_classification():
    assert is_high_risk("mount_iso_profile", {}) and is_high_risk("toggle_720p_edid", {})
    assert is_high_risk("enter_bios_burst", {"trigger": "confirm_usb_reset"})
    assert not is_high_risk("enter_bios_burst", {"trigger": "none"}) and not is_high_risk("key_press", {})


def test_tool_loop_and_events(tmp_path):
    async def go():
        store, mgr, eng = make(tmp_path)
        await mgr.apply_config()
        scripted(eng, [("", "", [call("c1", "key_press", {"key": "DELETE"})]), ("搞定", "", [])])
        await eng.start("按个键", attach_frame=True, auto_loop=True, max_steps=5, step_interval_ms=0)
        await eng.task
        types = [e["type"] for e in eng.transcript]
        assert "tool_call" in types and "tool_result" in types and types.count("observation") == 2
        tool_msgs = [m for m in eng.history if m["role"] == "tool"]
        assert tool_msgs and tool_msgs[0]["content"].startswith("成功")
        assert eng.state == "idle"
    asyncio.run(go())


def test_approval_approve_and_reject(tmp_path):
    async def go(approve):
        store, mgr, eng = make(tmp_path / str(approve))
        await mgr.apply_config()
        scripted(eng, [("", "", [call("c1", "mount_iso_profile", {"profile": "boot-ubuntu"})]), ("ok", "", [])])
        await eng.start("挂载", attach_frame=False, auto_loop=True, max_steps=4, step_interval_ms=0)
        for _ in range(100):
            if eng.pending:
                break
            await asyncio.sleep(0.02)
        assert eng.state == "waiting_approval" and len(eng.pending) == 1
        aid = next(iter(eng.pending))
        assert eng.approve(aid, approve)
        await eng.task
        tool_msg = next(m for m in eng.history if m["role"] == "tool")
        return mgr.status, tool_msg["content"], mgr.backend.profile
    _, msg, prof = asyncio.run(go(True))
    assert prof == "boot-ubuntu" and msg.startswith("成功")
    _, msg, prof = asyncio.run(go(False))
    assert prof == "runtime" and "拒绝" in msg


def test_no_approval_when_disabled(tmp_path):
    async def go():
        store, mgr, eng = make(tmp_path, safety={"require_approval_destructive": False, "action_settle_ms": 0})
        await mgr.apply_config()
        scripted(eng, [("", "", [call("c1", "mount_iso_profile", {"profile": "safe"})]), ("ok", "", [])])
        await eng.start("x", attach_frame=False, auto_loop=True, max_steps=4, step_interval_ms=0)
        await eng.task
        assert mgr.backend.profile == "safe" and not any(e["type"] == "approval_required" for e in eng.transcript)
    asyncio.run(go())


def test_text_only_with_vision_helper(tmp_path):
    async def go():
        store, mgr, eng = make(tmp_path, vision={"enabled": True, "api_key": "sk-vision-123456"})
        await mgr.apply_config()

        async def fake_desc(jpeg, w, h):
            assert jpeg[:2] == b"\xff\xd8" and (w, h) == (1280, 720)
            return "BIOS 主页 Save&Exit (700, 74)"
        eng._vision_describe = fake_desc
        await eng._observe()
        content = eng.history[-1]["content"]
        assert isinstance(content, str) and "BIOS 主页" in content and "1280x720" in content
        msgs = eng._prepare_messages()
        assert "image_url" not in str(msgs)
        assert eng.transcript[-1]["mode"] == "helper"
    asyncio.run(go())


def test_text_only_without_helper_and_native_vision(tmp_path):
    async def go():
        store, mgr, eng = make(tmp_path)
        await mgr.apply_config()
        await eng._observe()
        assert eng.transcript[-1]["mode"] == "none" and "image_url" not in str(eng._prepare_messages())
        store.update({"llm": {"supports_vision": True}})
        await eng._observe()
        c = eng.history[-1]["content"]
        assert isinstance(c, list) and c[1]["type"] == "image_url" and c[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        await eng._observe()
        msgs = eng._prepare_messages()
        assert str(msgs).count("data:image/jpeg") == 1  # 旧画面被省略
    asyncio.run(go())


def test_estop_cancels_and_repairs_history(tmp_path):
    async def go():
        store, mgr, eng = make(tmp_path)
        await mgr.apply_config()
        scripted(eng, [("", "", [call("c1", "wait_seconds", {"seconds": 10})]), ("never", "", [])])
        await eng.start("等", attach_frame=False, auto_loop=True, max_steps=4, step_interval_ms=0)
        await asyncio.sleep(0.15)
        assert eng.running
        await mgr.emergency_stop()
        assert not eng.running and eng.state == "idle"
        tool_msgs = [m for m in eng.history if m["role"] == "tool"]
        assert tool_msgs and "中断" in tool_msgs[0]["content"]
    asyncio.run(go())


def test_missing_api_key_reports_error(tmp_path):
    async def go():
        store = ConfigStore(tmp_path)
        mgr = KVMManager(store)
        eng = AgentEngine(mgr, store)
        await eng.start("hi")
        await eng.task
        assert any(e["type"] == "error" and "API Key" in e["message"] for e in eng.transcript)
    asyncio.run(go())


def test_bad_tool_arguments(tmp_path):
    async def go():
        store, mgr, eng = make(tmp_path)
        await mgr.apply_config()
        scripted(eng, [("", "", [{"id": "c1", "name": "mouse_click", "arguments": "{bad"}, call("c2", "mouse_click", {"x": 9999, "y": 1})]), ("ok", "", [])])
        await eng.start("x", attach_frame=False, auto_loop=True, max_steps=4, step_interval_ms=0)
        await eng.task
        res = [m["content"] for m in eng.history if m["role"] == "tool"]
        assert "不是合法 JSON" in res[0] and "超出画面" in res[1]
    asyncio.run(go())


def test_gamepad_keep_holding_and_auto_release(tmp_path):
    async def go():
        store, mgr, eng = make(tmp_path)
        await mgr.apply_config()
        scripted(eng, [
            ("", "", [call("c1", "gamepad_input", {"ly": -1.0, "buttons": ["A"], "keep_holding": True, "duration_ms": 0})]),
            ("ok", "", []),
        ])
        await eng.start("向前跑", mode="gaming", attach_frame=False, auto_loop=True, max_steps=3, step_interval_ms=0)
        await eng.task
        res = [m["content"] for m in eng.history if m["role"] == "tool"]
        assert "未松手" in res[0]
        # 循环结束后 finally 自动归中释放手柄，防止角色卡死一直跑
        assert mgr.backend.gp_state == (0, 0, 0, 0, 0)
    asyncio.run(go())


def test_gaming_repetition_and_static_frame_warning(tmp_path):
    async def go():
        store, mgr, eng = make(tmp_path, llm={"api_key": "sk-test-123456", "supports_vision": True, "enable_thinking": False})
        await mgr.apply_config()
        eng.mode = "gaming"
        eng._recent_sigs = ['gamepad_input:{"ly": -1}', 'gamepad_input:{"ly": -1}']
        await eng._observe()
        await eng._observe()  # 第二帧与第一帧静止相同
        last_obs = eng.history[-1]["content"][0]["text"]
        assert "连续重复" in last_obs and "几乎静止" in last_obs
    asyncio.run(go())


def test_key_press_count_and_sequence(tmp_path):
    async def go():
        store, mgr, eng = make(tmp_path)
        await mgr.apply_config()
        # BIOS Save & Exit tab (tab 4), item 0 -> 4x DOWN -> item 4 (Boot Override USB)
        mgr.backend.set_scene("bios")
        res1 = await eng.executor.execute("key_press", {"key": "DOWN", "count": 4, "interval_ms": 40})
        assert "×4" in res1 and mgr.backend.bios_item == 4
        res2 = await eng.executor.execute("key_sequence", {"keys": ["LEFT", "LEFT", "DOWN"], "interval_ms": 40})
        assert "3" in res2 and mgr.backend.bios_tab == 2 and mgr.backend.bios_item == 1
    asyncio.run(go())
