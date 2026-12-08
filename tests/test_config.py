import pytest
from pydantic import ValidationError

from workbench.config import PROVIDER_PRESETS, ConfigStore, mask_secret


def test_defaults_and_presets(tmp_path):
    s = ConfigStore(tmp_path)
    c = s.config
    assert c.llm.provider == "deepseek" and c.llm.model == "deepseek-chat" and c.llm.supports_vision is False
    assert c.pi.mode == "mock" and len(c.macros) == 4
    assert PROVIDER_PRESETS[0]["id"] == "deepseek"
    assert (tmp_path / "config.json").exists() and (tmp_path / "snapshots").is_dir()


def test_roundtrip_persistence(tmp_path):
    s = ConfigStore(tmp_path)
    assert s.config.llm.enable_thinking is True
    s.update({"llm": {"api_key": "sk-secret-123456", "model": "deepseek-reasoner", "enable_thinking": False}, "active_mode": "gaming"})
    s2 = ConfigStore(tmp_path)
    assert s2.config.llm.api_key == "sk-secret-123456" and s2.config.llm.model == "deepseek-reasoner" and s2.config.llm.enable_thinking is False
    assert s2.config.active_mode == "gaming"


def test_secret_masking_and_preserve(tmp_path):
    s = ConfigStore(tmp_path)
    s.update({"llm": {"api_key": "sk-secret-123456"}, "pi": {"password": "hunter2hunter2"}})
    m = s.masked()
    assert m["llm"]["api_key"] == mask_secret("sk-secret-123456") == "sk-****3456"
    assert m["llm"]["api_key_set"] is True and "hunter2" not in str(m)
    # 回传掩码值 / __UNCHANGED__ 不应覆盖
    s.update({"llm": {"api_key": m["llm"]["api_key"]}, "pi": {"password": "__UNCHANGED__"}})
    assert s.config.llm.api_key == "sk-secret-123456" and s.config.pi.password == "hunter2hunter2"
    # 显式空字符串才清除
    s.update({"llm": {"api_key": ""}})
    assert s.config.llm.api_key == ""


def test_invalid_update_keeps_old(tmp_path):
    s = ConfigStore(tmp_path)
    with pytest.raises(ValidationError):
        s.update({"pi": {"mode": "bogus"}})
    assert s.config.pi.mode == "mock"


def test_corrupt_file_recovers(tmp_path):
    (tmp_path / "config.json").write_text("{not json", encoding="utf-8")
    s = ConfigStore(tmp_path)
    assert s.config.llm.provider == "deepseek"
