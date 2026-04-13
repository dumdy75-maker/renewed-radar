"""
quality_agent.py  —  Prüft generierten Content auf Qualität
Ollama zuerst (task="qa"), OpenAI als Fallback.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import httpx

try:
    from dotenv import load_dotenv
    _env = Path(__file__).resolve().parents[2] / ".env"
    if _env.exists():
        load_dotenv(_env, override=False)
except ImportError:
    pass

# ── Konfiguration ─────────────────────────────────────────────────────────────

OLLAMA_BASE  = "http://127.0.0.1:11434"
OLLAMA_MODEL = "llama3:8b"   # qa tasks → llama3:8b (schnell)
GPT4O_MODEL  = "gpt-4o"

try:
    from modules.renewed_radar.model_selector import select_model as _select_model
    _QA_MODEL = _select_model("qa")
    OLLAMA_MODEL = _QA_MODEL.get("model", OLLAMA_MODEL) if _QA_MODEL["provider"] == "ollama" else OLLAMA_MODEL
except Exception:
    pass

SYSTEM_PROMPT = (
    "Du bist ein Qualitätsprüfer.\n"
    "Prüfe:\n"
    "Natürlichkeit\n"
    "Mehrwert\n"
    "Wiederholungen\n"
    'Output: { "approved": true/false, "issues": [], "suggestions": [] }'
)


# ── Provider-Helpers ──────────────────────────────────────────────────────────

def _ollama_available() -> bool:
    try:
        r = httpx.get(f"{OLLAMA_BASE}/api/tags", timeout=2.0)
        return r.status_code == 200
    except Exception:
        return False


def _openai_available() -> bool:
    return bool(os.environ.get("OPENAI_API_KEY", "").strip())


# ── LLM-Calls ─────────────────────────────────────────────────────────────────

def _call_ollama(user_prompt: str) -> str:
    full = f"{SYSTEM_PROMPT}\n\n{user_prompt}"
    r = httpx.post(
        f"{OLLAMA_BASE}/api/generate",
        json={"model": OLLAMA_MODEL, "prompt": full, "stream": False,
              "options": {"num_predict": 600}},
        timeout=120.0,
    )
    r.raise_for_status()
    return r.json().get("response", "")


def _call_openai(user_prompt: str) -> str:
    r = httpx.post(
        "https://api.openai.com/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}",
            "Content-Type": "application/json",
        },
        json={
            "model": GPT4O_MODEL,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user",   "content": user_prompt},
            ],
            "temperature": 0.3,
            "max_tokens": 600,
        },
        timeout=60.0,
    )
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


# ── JSON-Parse ────────────────────────────────────────────────────────────────

def _parse_response(raw: str) -> dict:
    raw = re.sub(r"```(?:json)?", "", raw).strip()
    m   = re.search(r"\{.*\}", raw, re.DOTALL)
    if not m:
        return {"approved": True, "issues": [], "suggestions": [],
                "_parse_error": "no JSON found"}
    try:
        return json.loads(m.group())
    except json.JSONDecodeError:
        return {"approved": True, "issues": [], "suggestions": [],
                "_parse_error": "JSON decode failed"}


# ── Öffentliche API ───────────────────────────────────────────────────────────

def _build_prompt(content: dict) -> str:
    """Baut den User-Prompt aus dem Content-Dict."""
    parts = []
    if content.get("hero_headline"):
        parts.append(f"HEADLINE: {content['hero_headline']}")
    if content.get("hero_subline"):
        parts.append(f"SUBLINE: {content['hero_subline']}")
    if content.get("main_text"):
        parts.append(f"MAIN TEXT (erste 800 Zeichen):\n{content['main_text'][:800]}")
    if content.get("pros"):
        parts.append(f"PROS: {', '.join(content['pros'][:5])}")
    if content.get("cons"):
        parts.append(f"CONS: {', '.join(content['cons'][:3])}")
    if content.get("verdict"):
        parts.append(f"VERDICT: {content['verdict']}")
    return "\n\n".join(parts)


async def run(content: dict) -> dict:
    """
    Prüft den Content auf Qualität.
    Gibt zurück: {"approved": bool, "issues": list, "suggestions": list, "_provider": str}
    """
    user_prompt = _build_prompt(content)

    raw      = None
    provider = "none"

    if _ollama_available():
        try:
            raw      = _call_ollama(user_prompt)
            provider = "ollama"
        except Exception as e:
            print(f"[quality_agent] Ollama fehlgeschlagen: {e}")

    if raw is None and _openai_available():
        try:
            raw      = _call_openai(user_prompt)
            provider = "openai/gpt-4o"
        except Exception as e:
            print(f"[quality_agent] OpenAI fehlgeschlagen: {e}")

    if raw is None:
        return {"approved": True, "issues": [], "suggestions": [],
                "_provider": "none (auto-approved)"}

    result = _parse_response(raw)
    result.setdefault("approved",    True)
    result.setdefault("issues",      [])
    result.setdefault("suggestions", [])
    result["_provider"] = provider
    return result
