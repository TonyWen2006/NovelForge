"""Zero-dependency Multi-Model Provider Router (`manual_web` <-> `api_router` <-> `mock`).

Implements Requirement 5 (Multi-Model Role Division):
- `planner_reviewer` (Strong Reasoning Model): outlines, logic/state audit, and surgical JSON patch generation.
- `prose_writer` (Chinese Literary Model, e.g. Gemini): chapter prose drafting.
- `memory_extractor` (Low-Cost / Local Model, e.g. Gemini Flash / DeepSeek / Ollama): chapter summary & state deltas.

API keys are read strictly from environment variables (or git-ignored `.nf_providers.local.json`)
so credentials are NEVER stored in tracked project ledgers.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable


@dataclass
class RoleModelEndpoint:
    provider: str  # "gemini_native" | "openai_compatible" | "mock"
    model: str
    base_url: str = ""
    api_key_env: str = ""
    temperature: float = 0.7
    max_tokens: int = 8192

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RoleModelEndpoint:
        return cls(
            provider=str(data.get("provider", "gemini_native")),
            model=str(data.get("model", "gemini-2.5-pro")),
            base_url=str(data.get("base_url", "")),
            api_key_env=str(data.get("api_key_env", "GEMINI_API_KEY")),
            temperature=float(data.get("temperature", 0.7)),
            max_tokens=int(data.get("max_tokens", 8192)),
        )


@dataclass
class RouterConfig:
    """Project or workspace model routing configuration (safe to persist: holds env var names, NOT raw keys)."""

    mode: str = "manual_web"  # "manual_web" | "api_router" | "mock"
    roles: dict[str, RoleModelEndpoint] = field(
        default_factory=lambda: {
            "planner_reviewer": RoleModelEndpoint(
                provider="openai_compatible",
                model="gpt-5.4",
                base_url="https://api.openai.com/v1",
                api_key_env="OPENAI_API_KEY",
                temperature=0.2,
            ),
            "prose_writer": RoleModelEndpoint(
                provider="gemini_native",
                model="gemini-2.5-pro",
                base_url="https://generativelanguage.googleapis.com/v1beta",
                api_key_env="GEMINI_API_KEY",
                temperature=0.85,
            ),
            "memory_extractor": RoleModelEndpoint(
                provider="gemini_native",
                model="gemini-2.5-flash",
                base_url="https://generativelanguage.googleapis.com/v1beta",
                api_key_env="GEMINI_API_KEY",
                temperature=0.1,
            ),
        }
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "roles": {k: v.to_dict() for k, v in self.roles.items()},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RouterConfig:
        default = cls()
        roles = dict(default.roles)
        for k, v in (data.get("roles") or {}).items():
            roles[k] = RoleModelEndpoint.from_dict(v)
        return cls(mode=str(data.get("mode", "manual_web")), roles=roles)


def get_router_config_path(project_dir: Path) -> Path:
    return project_dir / "state" / "router_config.json"


def load_router_config(project_dir: Path) -> RouterConfig:
    path = get_router_config_path(project_dir)
    if not path.exists():
        return RouterConfig()
    return RouterConfig.from_dict(json.loads(path.read_text(encoding="utf-8")))


def save_router_config(project_dir: Path, config: RouterConfig) -> Path:
    path = get_router_config_path(project_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def extract_json_block(text: str) -> Any:
    """Extract a JSON object or array from an LLM response (handles ```json fences cleanly)."""
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    candidate = fenced.group(1).strip() if fenced else text.strip()
    return json.loads(candidate)


class MultiModelRouter:
    """Executes role-dispatched LLM calls via stdlib HTTPS or deterministic test hooks."""

    def __init__(
        self,
        config: RouterConfig,
        local_keys_file: Path | None = None,
        mock_handler: Callable[[str, str], str] | None = None,
    ) -> None:
        self.config = config
        self.mock_handler = mock_handler
        self._local_keys: dict[str, str] = {}
        if local_keys_file and local_keys_file.exists():
            self._local_keys = json.loads(local_keys_file.read_text(encoding="utf-8"))

    def _resolve_api_key(self, env_name: str) -> str:
        if not env_name:
            return ""
        return os.environ.get(env_name, "") or self._local_keys.get(env_name, "")

    def complete(self, role: str, prompt: str, system_prompt: str = "") -> str:
        if self.config.mode == "manual_web":
            raise RuntimeError("Router is in 'manual_web' mode; export prompts instead of calling live APIs.")

        endpoint = self.config.roles.get(role)
        if endpoint is None:
            raise KeyError(f"Unknown router role '{role}'. Expected one of {sorted(self.config.roles.keys())}")

        if self.config.mode == "mock" or endpoint.provider == "mock":
            if self.mock_handler is not None:
                return self.mock_handler(role, prompt)
            return self._default_mock_response(role, prompt)

        if endpoint.provider == "gemini_native":
            return self._call_gemini_native(endpoint, prompt, system_prompt)
        if endpoint.provider == "openai_compatible":
            return self._call_openai_compatible(endpoint, prompt, system_prompt)
        raise ValueError(f"Unsupported provider '{endpoint.provider}' for role '{role}'")

    def _call_gemini_native(self, ep: RoleModelEndpoint, prompt: str, system_prompt: str) -> str:
        api_key = self._resolve_api_key(ep.api_key_env)
        if not api_key:
            raise PermissionError(
                f"Missing API key in environment variable '{ep.api_key_env}' for Gemini model '{ep.model}'."
            )
        base = (ep.base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        url = f"{base}/models/{ep.model}:generateContent?key={api_key}"
        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": ep.temperature,
                "maxOutputTokens": ep.max_tokens,
            },
        }
        if system_prompt.strip():
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}

        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        candidates = data.get("candidates") or []
        if not candidates:
            raise RuntimeError(f"Gemini returned no candidates: {data}")
        parts = (candidates[0].get("content") or {}).get("parts") or []
        return "".join(str(p.get("text", "")) for p in parts)

    def _call_openai_compatible(self, ep: RoleModelEndpoint, prompt: str, system_prompt: str) -> str:
        api_key = self._resolve_api_key(ep.api_key_env)
        base = (ep.base_url or "https://api.openai.com/v1").rstrip("/")
        is_local_ollama = "127.0.0.1" in base or "localhost" in base
        if not api_key and not is_local_ollama:
            raise PermissionError(
                f"Missing API key in environment variable '{ep.api_key_env}' for endpoint '{base}'."
            )

        url = f"{base}/chat/completions"
        messages: list[dict[str, str]] = []
        if system_prompt.strip():
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        payload = {
            "model": ep.model,
            "messages": messages,
            "temperature": ep.temperature,
            "max_tokens": ep.max_tokens,
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError(f"OpenAI-compatible endpoint returned no choices: {data}")
        return str((choices[0].get("message") or {}).get("content", ""))

    @staticmethod
    def _default_mock_response(role: str, prompt: str) -> str:
        if role == "prose_writer":
            # Generate deterministic clean Chinese prose (~2550 CJK chars) without forbidden AI clichés
            unit = (
                "海雾顺着青石板缝隙漫进檐下，沈砚按住铁皮茶叶盒的边缘，听见巷口铁棚传来细微的水滴敲击声。\n\n"
                "“昨晚十点前确实有人来敲过三号门，”看门老妇把铜钥匙扣在掌心里，目光扫过他袖口露出的牛皮本子，“没留名字，只问老林那只木匣还在不在。”\n\n"
                "沈砚没有急着接话，指腹沿着门框下半截那道尚未干透的泥水擦痕轻轻抹过，心里默默盘算着时间差与退路。\n\n"
            )
            body = unit * 22
            return f"第1章 雾夜核查\n\n{body}"
        if role == "planner_reviewer":
            return '```json\n{"approved": true, "notes": [], "patches": []}\n```'
        if role == "memory_extractor":
            return '```json\n{"characters": [], "items": [], "evidence": [], "timeline": [], "foreshadowing_updates": []}\n```'
        return "{}"
