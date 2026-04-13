"""
rewrite_agent.py  —  Verbessert Content basierend auf Quality-Agent-Vorschlägen
Ollama zuerst, OpenAI als Fallback.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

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
OLLAMA_MODEL = "llama3"
GPT4O_MODEL  = "gpt-4o"

SYSTEM_PROMPT = (
    "Du bist ein Content Optimierer.\n"
    "Verbessere:\n"
    "Lesbarkeit\n"
    "Natürlichkeit\n"
    'Output: { "text": "" }'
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
              "options": {"num_predict": 1200}},
        timeout=180.0,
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
            "temperature": 0.6,
            "max_tokens": 1200,
        },
        timeout=90.0,
    )
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


# ── JSON-Parse ────────────────────────────────────────────────────────────────

def _parse_text(raw: str) -> str | None:
    """Extrahiert den 'text' Wert aus der LLM-Antwort."""
    raw = re.sub(r"```(?:json)?", "", raw).strip()
    m   = re.search(r'\{.*"text"\s*:\s*"(.*?)"\s*\}', raw, re.DOTALL)
    if m:
        return m.group(1).replace("\\n", "\n").replace('\\"', '"')
    # Fallback: ganzen JSON-Block parsen
    m2 = re.search(r"\{.*\}", raw, re.DOTALL)
    if m2:
        try:
            d = json.loads(m2.group())
            if "text" in d:
                return d["text"]
        except Exception:
            pass
    return None


# ── Welches Feld soll verbessert werden? ─────────────────────────────────────

_REWRITE_FIELDS = ["main_text", "hero_subline", "verdict"]


def _build_prompt(content: dict, suggestions: list) -> tuple[str, str]:
    """
    Wählt das wichtigste Feld für Rewrite und baut den Prompt.
    Gibt (field_name, user_prompt) zurück.
    """
    # Priorität: main_text > hero_subline > verdict
    field = next((f for f in _REWRITE_FIELDS if content.get(f)), "main_text")
    text  = content.get(field, "")

    suggestion_text = "\n".join(f"- {s}" for s in suggestions) if suggestions else "Allgemein verbessern."

    user_prompt = (
        f"Verbesserungsvorschläge:\n{suggestion_text}\n\n"
        f"Zu verbessernder Text ({field}):\n{text[:1000]}\n\n"
        f'Antworte NUR mit: {{ "text": "verbesserter text hier" }}'
    )
    return field, user_prompt


# ── Öffentliche API ───────────────────────────────────────────────────────────

async def run(content: dict, suggestions: list) -> dict:
    """
    Verbessert den Content basierend auf den Suggestions.
    Gibt das verbesserte Content-Dict zurück (unveränderter Rest bleibt erhalten).
    """
    field, user_prompt = _build_prompt(content, suggestions)

    raw      = None
    provider = "none"

    if _ollama_available():
        try:
            raw      = _call_ollama(user_prompt)
            provider = "ollama"
        except Exception as e:
            print(f"[rewrite_agent] Ollama fehlgeschlagen: {e}")

    if raw is None and _openai_available():
        try:
            raw      = _call_openai(user_prompt)
            provider = "openai/gpt-4o"
        except Exception as e:
            print(f"[rewrite_agent] OpenAI fehlgeschlagen: {e}")

    if raw is None:
        print(f"[rewrite_agent] Kein Provider verfügbar — Original beibehalten")
        return {**content, "_rewrite_provider": "none"}

    improved = _parse_text(raw)
    if improved and len(improved) > 50:
        updated = dict(content)
        updated[field]              = improved
        updated["_rewrite_field"]   = field
        updated["_rewrite_provider"] = provider
        return updated

    print(f"[rewrite_agent] Parse fehlgeschlagen — Original beibehalten")
    return {**content, "_rewrite_provider": "none (parse failed)"}
