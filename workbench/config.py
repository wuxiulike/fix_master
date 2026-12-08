"""配置模型与持久化（含密钥掩码）。"""
from __future__ import annotations

import copy
import json
import threading
import time
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = ROOT / "data"
SKILL_DIR = ROOT / "zero-kvm-direct-install"

SECRET_PATHS = {("llm", "api_key"), ("vision", "api_key"), ("pi", "password")}
UNCHANGED = "__UNCHANGED__"


class LLMConfig(BaseModel):
    provider: str = "deepseek"
    base_url: str = "https://api.deepseek.com/v1"
    api_key: str = ""
    model: str = "deepseek-chat"
    supports_vision: bool = False
    enable_thinking: bool = True
    temperature: float = 0.2
    max_tokens: int = 4096
    max_steps: int = 12
    timeout_sec: int = 60


class VisionHelperConfig(BaseModel):
    enabled: bool = False
    provider: str = "qwen"
    base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    api_key: str = ""
    model: str = "qwen-vl-max"
    timeout_sec: int = 45


class PiConnectionConfig(BaseModel):
    mode: Literal["mock", "ssh"] = "mock"
    host: str = "192.168.1.100"
    port: int = 22
    username: str = "pi"
    auth_type: Literal["key", "password"] = "key"
    key_path: str = "~/.ssh/id_rsa"
    password: str = ""
    expected_host_fingerprint: str = ""
    verify_host_key: bool = True
    video_source: Literal["ssh_poll", "external_mjpeg"] = "ssh_poll"
    external_stream_url: str = ""
    target_fps: float = 2.0
    jpeg_quality: int = 80
    use_sudo: bool = True


class SafetyConfig(BaseModel):
    require_approval_destructive: bool = True
    auto_load_skill: bool = True
    include_j4125_handoff: bool = False
    action_settle_ms: int = 600
    target_disk_hint: str = "TARGET_DISK_MODEL"
    install_username: str = "pi"
    install_hostname: str = "fixmaster-host"
    install_timezone: str = "Asia/Shanghai"
    proxy_url: str = ""


class MacroStep(BaseModel):
    action: Literal["key_press", "key_combo", "type", "mouse_move", "mouse_click", "sleep"]
    value: str = ""
    x: int = 0
    y: int = 0
    duration_ms: int = 100


class MacroConfig(BaseModel):
    id: str
    name: str
    category: Literal["gaming", "install", "repair"] = "gaming"
    loop_count: int = 1
    steps: list[MacroStep] = Field(default_factory=list)


def builtin_macros() -> list[MacroConfig]:
    S = MacroStep
    return [
        MacroConfig(
            id="bios-enter-burst", name="BIOS 连按 DEL", category="install", loop_count=40,
            steps=[S(action="key_press", value="DELETE"), S(action="sleep", duration_ms=250)],
        ),
        MacroConfig(
            id="live-terminal", name="打开 Live 终端", category="repair", loop_count=1,
            steps=[S(action="key_combo", value="CTRL+ALT+T"), S(action="sleep", duration_ms=2500)],
        ),
        MacroConfig(
            id="wasd-patrol", name="WASD 方形巡逻", category="gaming", loop_count=3,
            steps=[
                S(action="key_press", value="D"), S(action="sleep", duration_ms=150),
                S(action="key_press", value="D"), S(action="sleep", duration_ms=150),
                S(action="key_press", value="S"), S(action="sleep", duration_ms=150),
                S(action="key_press", value="S"), S(action="sleep", duration_ms=150),
                S(action="key_press", value="A"), S(action="sleep", duration_ms=150),
                S(action="key_press", value="A"), S(action="sleep", duration_ms=150),
                S(action="key_press", value="W"), S(action="sleep", duration_ms=150),
                S(action="key_press", value="W"), S(action="sleep", duration_ms=150),
            ],
        ),
        MacroConfig(
            id="rapid-fire", name="连点左键", category="gaming", loop_count=20,
            steps=[S(action="mouse_click", x=640, y=360), S(action="sleep", duration_ms=120)],
        ),
    ]


class AppConfig(BaseModel):
    llm: LLMConfig = Field(default_factory=LLMConfig)
    vision: VisionHelperConfig = Field(default_factory=VisionHelperConfig)
    pi: PiConnectionConfig = Field(default_factory=PiConnectionConfig)
    safety: SafetyConfig = Field(default_factory=SafetyConfig)
    macros: list[MacroConfig] = Field(default_factory=builtin_macros)
    active_mode: Literal["install", "repair", "gaming"] = "install"


PROVIDER_PRESETS: list[dict[str, Any]] = [
    {"id": "deepseek", "name": "DeepSeek", "base_url": "https://api.deepseek.com/v1",
     "models": [{"id": "deepseek-flash", "vision": True}, {"id": "deepseek-v4-pro", "vision": True},
                {"id": "deepseek-chat", "vision": False}, {"id": "deepseek-reasoner", "vision": False}]},
    {"id": "openai", "name": "OpenAI", "base_url": "https://api.openai.com/v1",
     "models": [{"id": "gpt-4o", "vision": True}, {"id": "gpt-4.1", "vision": True}]},
    {"id": "qwen", "name": "阿里云百炼 / Qwen", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
     "models": [{"id": "qwen-vl-max", "vision": True}, {"id": "qwen2.5-vl-72b-instruct", "vision": True},
                {"id": "qwen-plus", "vision": False}]},
    {"id": "siliconflow", "name": "SiliconFlow", "base_url": "https://api.siliconflow.cn/v1",
     "models": [{"id": "deepseek-ai/DeepSeek-V3", "vision": False},
                {"id": "deepseek-ai/DeepSeek-VL2", "vision": True},
                {"id": "Qwen/Qwen2.5-VL-72B-Instruct", "vision": True}]},
    {"id": "gemini", "name": "Gemini (OpenAI 兼容)", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
     "models": [{"id": "gemini-2.5-flash", "vision": True}]},
    {"id": "openrouter", "name": "OpenRouter", "base_url": "https://openrouter.ai/api/v1",
     "models": [{"id": "deepseek/deepseek-chat", "vision": False}, {"id": "openai/gpt-4o", "vision": True},
                {"id": "google/gemini-2.5-flash", "vision": True}]},
    {"id": "ollama", "name": "Ollama 本地", "base_url": "http://127.0.0.1:11434/v1",
     "models": [{"id": "qwen2.5vl:7b", "vision": True}]},
    {"id": "custom", "name": "自定义 (OpenAI 兼容)", "base_url": "", "models": []},
]


def mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "****"
    return value[:3] + "****" + value[-4:]


def _is_unchanged(value: Any) -> bool:
    return isinstance(value, str) and ("****" in value or value == UNCHANGED)


def _merge(cur: dict, new: dict, path: tuple[str, ...]) -> None:
    for k, v in new.items():
        p = path + (k,)
        if isinstance(v, dict) and isinstance(cur.get(k), dict):
            _merge(cur[k], v, p)
        elif p in SECRET_PATHS and _is_unchanged(v):
            continue
        else:
            cur[k] = v


class ConfigStore:
    def __init__(self, data_dir: Path | str | None = None):
        self.data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
        self.snap_dir = self.data_dir / "snapshots"
        self.path = self.data_dir / "config.json"
        self.snap_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.config = self._load()

    def _load(self) -> AppConfig:
        if self.path.exists():
            try:
                return AppConfig.model_validate(json.loads(self.path.read_text(encoding="utf-8")))
            except Exception:
                backup = self.path.with_suffix(f".bad-{int(time.time())}.json")
                try:
                    self.path.replace(backup)
                except OSError:
                    pass
        cfg = AppConfig()
        self.config = cfg
        self.save()
        return cfg

    def save(self) -> None:
        with self._lock:
            self.path.write_text(self.config.model_dump_json(indent=2), encoding="utf-8")

    def masked(self) -> dict:
        d = self.config.model_dump()
        for sect, key in SECRET_PATHS:
            d[sect][key + "_set"] = bool(d[sect][key])
            d[sect][key] = mask_secret(d[sect][key])
        return d

    def update(self, data: dict) -> AppConfig:
        with self._lock:
            cur = copy.deepcopy(self.config.model_dump())
            _merge(cur, data, ())
            new = AppConfig.model_validate(cur)  # 失败则抛 ValidationError，原配置不变
            self.config = new
            self.save()
            return new
