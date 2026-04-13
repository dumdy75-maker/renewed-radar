"""
modules/renewed_radar/model_selector.py
Wählt das passende Modell je nach Task-Typ.
Strategie: Ollama zuerst (lokal), Claude/OpenAI als Fallback.

Für systemweites Routing: core.model_router (enthält alle Modelle inkl. gpt-5.4).
Dieses Modul ist auf renewed_radar Pipeline spezialisiert.
"""
from __future__ import annotations

import os
import httpx

OLLAMA_BASE = "http://127.0.0.1:11434"

# Modell-Routing
OLLAMA_CONTENT_MODEL = "qwen2.5:14b"
OLLAMA_FAST_MODEL    = "llama3:8b"
OPENAI_CODE_MODEL    = os.getenv("OPENAI_MODEL_CODE", "gpt-4o")
OPENAI_FAST_MODEL    = os.getenv("OPENAI_MODEL_FAST", "gpt-4o-mini")
OPENAI_REASONING     = os.getenv("OPENAI_MODEL_REASONING", "gpt-5.4")
OPENAI_DEFAULT_MODEL = OPENAI_CODE_MODEL

# Task-Typen, bei denen OpenAI bevorzugt wird
OPENAI_PREFERRED_TASKS = {"code", "algorithm", "reasoning"}

# Task → Modell Mapping (renewed_radar Pipeline)
TASK_MODEL_MAP = {
    "content":   OLLAMA_CONTENT_MODEL,
    "seo":       OLLAMA_CONTENT_MODEL,
    "rewrite":   OLLAMA_CONTENT_MODEL,
    "qa":        OLLAMA_FAST_MODEL,
    "fast":      OLLAMA_FAST_MODEL,
    "default":   OLLAMA_FAST_MODEL,
    "algorithm": OPENAI_REASONING,    # Decision Engine → gpt-5.4
    "reasoning": OPENAI_REASONING,    # Komplexes Reasoning → gpt-5.4
}


def _ollama_models() -> list[str]:
    """Gibt Liste der geladenen Ollama-Modelle zurück."""
    try:
        r = httpx.get(f"{OLLAMA_BASE}/api/tags", timeout=2.0)
        if r.status_code == 200:
            return [m["name"] for m in r.json().get("models", [])]
    except Exception:
        pass
    return []


def ollama_available() -> bool:
    try:
        r = httpx.get(f"{OLLAMA_BASE}/api/tags", timeout=2.0)
        return r.status_code == 200
    except Exception:
        return False


def select_model(task_type: str) -> dict:
    """
    Gibt zurück: {"provider": "ollama"|"openai", "model": "<name>"}

    task_type: "content" | "seo" | "rewrite" | "qa" | "fast" | "code"
    """
    if task_type in OPENAI_PREFERRED_TASKS:
        return {"provider": "openai", "model": OPENAI_CODE_MODEL}

    if not ollama_available():
        return {"provider": "openai", "model": OPENAI_DEFAULT_MODEL}

    desired = TASK_MODEL_MAP.get(task_type, OLLAMA_FAST_MODEL)

    # Prüfen ob gewünschtes Modell verfügbar ist, sonst Fallback
    available = _ollama_models()
    if any(desired in m or m.startswith(desired.split(":")[0]) for m in available):
        # Exakten Namen aus der Liste nehmen
        for m in available:
            if m == desired or m.startswith(desired):
                return {"provider": "ollama", "model": m}

    # Fallback: llama3:8b oder erstes verfügbares Modell
    for fallback in [OLLAMA_FAST_MODEL, "llama3:latest", "mistral:latest"]:
        if any(fallback in m for m in available):
            for m in available:
                if fallback in m:
                    return {"provider": "ollama", "model": m}

    if available:
        return {"provider": "ollama", "model": available[0]}

    return {"provider": "openai", "model": OPENAI_DEFAULT_MODEL}
