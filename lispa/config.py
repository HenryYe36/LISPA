"""Load llm_config.json and resolve ${ENV} references. Never prints the key."""
import json
import os
import re

_ENV_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")

DEFAULTS = {
    "provider": "openai",
    "model": "gpt-4.1-2025-04-14",
    "api_url": "https://api.openai.com/v1/chat/completions",
    "temperature": {"doc": 0.3, "program": 0.7, "integration": 0.7},
    "sleep_between_calls_s": 10,
    "max_retries": 3,
    "timeout_s": 180,
}


def _resolve_env(value):
    if isinstance(value, str):
        def sub(m):
            v = os.environ.get(m.group(1))
            if v is None:
                raise SystemExit(f"environment variable {m.group(1)} referenced in llm_config is not set (in Docker, "
                                 f"export it inside the container or pass `docker run -e {m.group(1)}`)")
            return v
        return _ENV_RE.sub(sub, value)
    if isinstance(value, dict):
        return {k: _resolve_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve_env(v) for v in value]
    return value


def load_llm_config(path):
    """Config dict with defaults filled in and ${ENV} resolved."""
    if not os.path.isfile(path):
        raise SystemExit(f"LLM config {path} not found: copy llm_config.example.json to {path} and set the key, "
                         f"or use --llm_mode cache for a program with shipped analyzer outputs (see README)")
    with open(path, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    cfg.pop("_comment", None)
    merged = dict(DEFAULTS)
    merged.update(cfg)
    merged["temperature"] = {**DEFAULTS["temperature"], **(cfg.get("temperature") or {})}
    return _resolve_env(merged)


def redacted(cfg):
    """Copy of the config safe for logging."""
    c = json.loads(json.dumps(cfg))
    if c.get("api_key"):
        c["api_key"] = "***"
    return c
