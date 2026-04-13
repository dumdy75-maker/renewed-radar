"""
content_generator.py  —  GPT-4o Content für Renewed Radar Affiliate-Seiten
Ollama als Entwurfs-Fallback wenn GPT-4o nicht erreichbar.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any

import httpx
from pathlib import Path

# .env laden (OPENAI_API_KEY etc.)
try:
    from dotenv import load_dotenv
    _env_file = Path(__file__).resolve().parents[2] / ".env"
    if _env_file.exists():
        load_dotenv(_env_file, override=False)
except ImportError:
    pass

# ── Modell-Konfiguration ──────────────────────────────────────────────────────

GPT4O_MODEL = "gpt-4o"
OLLAMA_BASE  = "http://127.0.0.1:11434"
OLLAMA_MODEL = "qwen2.5:14b"   # content tasks → qwen2.5:14b; fallback via model_selector

try:
    from modules.renewed_radar.model_selector import select_model as _select_model
    _CONTENT_MODEL = _select_model("content")
    OLLAMA_MODEL = _CONTENT_MODEL.get("model", OLLAMA_MODEL) if _CONTENT_MODEL["provider"] == "ollama" else OLLAMA_MODEL
except Exception:
    pass

SYSTEM_PROMPT = (
    "Du bist ein professioneller deutscher SEO-Texter für Amazon Renewed Produkte. "
    "Schreibe ehrliche, informative Texte die:\n"
    "- Den konkreten Produktnamen verwenden (KEIN generischer Text)\n"
    "- Technische Details aus dem Titel extrahieren (RAM, SSD, Prozessor etc.)\n"
    "- Ehrliche Vor- und Nachteile von Renewed/Generalüberholt erklären\n"
    "- Renewed vs Neu vergleichen (qualitativ, KEINE Preisangaben)\n"
    "- Google E-E-A-T Standards erfüllen (Expertise, Erfahrung, Autorität, Vertrauen)\n"
    "- Natürliches Deutsch verwenden, keine Werbung oder Superlative\n"
    "Antworte ausschließlich mit validem JSON ohne Markdown-Codeblöcke."
)

# ── Provider-Auswahl ──────────────────────────────────────────────────────────

def _ollama_available() -> bool:
    try:
        r = httpx.get(f"{OLLAMA_BASE}/api/tags", timeout=2.0)
        return r.status_code == 200
    except Exception:
        return False


def _openai_available() -> bool:
    return bool(os.environ.get("OPENAI_API_KEY", "").strip())


# ── OpenAI Call ───────────────────────────────────────────────────────────────

def _call_openai(user_prompt: str) -> str:
    api_key = os.environ["OPENAI_API_KEY"]
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": GPT4O_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user",   "content": user_prompt},
        ],
        "temperature": 0.7,
        "max_tokens": 2000,
    }
    r = httpx.post(
        "https://api.openai.com/v1/chat/completions",
        headers=headers,
        json=payload,
        timeout=90.0,
    )
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


# ── Ollama Call ───────────────────────────────────────────────────────────────

def _call_ollama(user_prompt: str) -> str:
    full_prompt = f"{SYSTEM_PROMPT}\n\n{user_prompt}"
    payload = {
        "model": OLLAMA_MODEL,
        "prompt": full_prompt,
        "stream": False,
        "options": {"num_predict": 2000},
    }
    r = httpx.post(f"{OLLAMA_BASE}/api/generate", json=payload, timeout=120.0)
    r.raise_for_status()
    return r.json().get("response", "")


# ── JSON-Extraktion ───────────────────────────────────────────────────────────

def _extract_json(raw: str) -> dict:
    """Extrahiert JSON aus LLM-Antwort. 4-stufige Repair-Pipeline."""
    # Markdown-Code-Blöcke entfernen
    raw = re.sub(r"```(?:json)?", "", raw).strip()
    # Ersten { ... } Block finden
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        raise ValueError(f"Kein JSON in Antwort gefunden:\n{raw[:300]}")
    text = match.group()

    # Stufe 1: direkt
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Stufe 2: Steuerzeichen entfernen
    text2 = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', text)
    try:
        return json.loads(text2)
    except json.JSONDecodeError:
        pass

    # Stufe 3: Unescapte Newlines + Tabs in Strings fixen
    def _fix_ws(s: str) -> str:
        result, in_string, prev = [], False, ''
        for ch in s:
            if ch == '"' and prev != '\\':
                in_string = not in_string
            if in_string:
                if ch == '\n':   result.append('\\n')
                elif ch == '\r': result.append('\\r')
                elif ch == '\t': result.append('\\t')
                else:            result.append(ch)
            else:
                result.append(ch)
            prev = ch
        return ''.join(result)
    text3 = _fix_ws(text2)
    try:
        return json.loads(text3)
    except json.JSONDecodeError:
        pass

    # Stufe 4: json5 (tolerant gegenüber trailing commas, einfache Anführungszeichen)
    try:
        import json5  # type: ignore
        return json5.loads(text3)
    except Exception:
        pass

    # Stufe 5: Feld-für-Feld Extraktion via Regex als letzter Ausweg
    try:
        return _regex_extract(text)
    except Exception as e:
        raise ValueError(f"Alle JSON-Repair-Strategien fehlgeschlagen: {e}\n{text[:400]}")


def _regex_extract(text: str) -> dict:
    """Extrahiert die bekannten Felder per Regex — Fallback wenn JSON kaputt ist."""
    def _str(key: str) -> str:
        m = re.search(rf'"{key}"\s*:\s*"((?:[^"\\]|\\.)*)"', text, re.DOTALL)
        return m.group(1).replace('\\n', '\n').replace('\\"', '"') if m else ""

    def _list(key: str) -> list:
        m = re.search(rf'"{key}"\s*:\s*\[(.*?)\]', text, re.DOTALL)
        if not m:
            return []
        items = re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(1))
        return [i.replace('\\n', ' ').strip() for i in items if i.strip()]

    def _faq() -> list:
        pairs = re.findall(
            r'"question"\s*:\s*"((?:[^"\\]|\\.)*)"\s*,\s*"answer"\s*:\s*"((?:[^"\\]|\\.)*)"',
            text, re.DOTALL
        )
        return [{"question": q.replace('\\"', '"'), "answer": a.replace('\\"', '"')} for q, a in pairs]

    result = {
        "page_title":        _str("page_title"),
        "meta_description":  _str("meta_description"),
        "hero_headline":     _str("hero_headline"),
        "hero_subline":      _str("hero_subline"),
        "feature_highlights": _list("feature_highlights"),
        "main_text":         _str("main_text"),
        "pros":              _list("pros"),
        "cons":              _list("cons"),
        "faq":               _faq(),
        "verdict":           _str("verdict"),
        "cta_text":          _str("cta_text"),
    }
    # Mindest-Validierung
    if not result["hero_headline"] and not result["page_title"]:
        raise ValueError("Regex-Extraktion: keine verwertbaren Felder gefunden")
    return result


# ── Prompt Builder ────────────────────────────────────────────────────────────

_CATEGORY_HINTS = {
    "laptop": (
        "Extrahiere aus dem Titel: CPU-Modell, RAM-Größe, SSD-Kapazität, Windows-Version. "
        "Schreibe über: Leistung für Office/Home-Office, Akkulaufzeit bei Renewed, "
        "Display-Qualität, Tastatur, Mobilität. Erkläre was 'Generalüberholt' bei einem "
        "Laptop bedeutet (BIOS-Reset, Akku-Status, Kratzer möglich). "
        "Zielgruppe: Studierende, Freelancer, Heimanwender."
    ),
    "smartphone": (
        "Extrahiere aus dem Titel: Modellgeneration, Speichergröße, Farbe. "
        "Schreibe über: Kamerasystem dieser Generation, Prozessor, iOS-Kompatibilität, "
        "Akku-Zustand bei Renewed (wichtiges Thema!), Face ID / Touch ID, "
        "5G-Unterstützung falls zutreffend. "
        "Erkläre: Was bedeutet 'Generalüberholt' beim iPhone — Akku oft erneuert, "
        "keine Kratzer der Klasse A. Zielgruppe: Sparorientierte iPhone-Nutzer."
    ),
    "tablet": (
        "Extrahiere aus dem Titel: iPad-Generation/Jahr, Display-Größe, Speicher, WiFi/Cellular. "
        "Schreibe über: Display-Qualität Retina, iPadOS-Unterstützung, Apple Pencil "
        "Kompatibilität, Nutzungsszenarien (Schule, Streaming, Zeichnen). "
        "Renewed-spezifisch: Akku-Kapazität, eventuelle Kratzer, Software-Reset. "
        "Zielgruppe: Schüler, Studierende, Kreative."
    ),
    "audio": (
        "Extrahiere aus dem Titel: Modellname, ANC-Qualität (falls vorhanden), "
        "Akkulaufzeit in Stunden, Verbindungsstandard. "
        "Schreibe über: Klangprofil (Bässe, Mitten, Höhen), ANC-Effektivität, "
        "Tragekomfort, Mikrofon-Qualität, Multipoint-Verbindung. "
        "Renewed-spezifisch: Akku-Degradation bei Kopfhörern, Ohrpolster-Zustand. "
        "Zielgruppe: Musikhörer, Pendler, Home-Office-Nutzer."
    ),
    "wearables": (
        "Extrahiere aus dem Titel: Modell, GPS-Features, Akkulaufzeit in Tagen. "
        "Schreibe über: GPS-Genauigkeit, Gesundheitsfunktionen (Herzrate, SpO2), "
        "Sportmodi und Anzahl, Wasserbeständigkeit, Kompatibilität (iOS/Android). "
        "Renewed-spezifisch: Armband-Zustand, Akku-Kapazität nach Aufbereitung. "
        "Zielgruppe: Läufer, Sportler, Gesundheitsbewusste."
    ),
    "sonstiges": (
        "Extrahiere aus dem Titel: Modellname, Saugleistung in Pa, Navigationstechnik (LiDAR etc.). "
        "Schreibe über: Saugleistung, Mapping-Qualität, Wischfunktion (falls vorhanden), "
        "Geräuschpegel, App-Steuerung, Hinderniserkennung. "
        "Renewed-spezifisch: Bürsten-Zustand, Akku-Kapazität, Sensor-Kalibrierung. "
        "Zielgruppe: Haushalte, die Zeit sparen wollen."
    ),
    "smart home": (
        "Extrahiere aus dem Titel: Produktname, Displaygröße (falls vorhanden), Alexa/Google-Kompatibilität. "
        "Schreibe über: Smart-Home-Integration, Sprachsteuerung, Display-Funktionen, "
        "Musik/Streaming-Fähigkeiten, Routinen und Automatisierungen, Datenschutz-Aspekte. "
        "Für Saugroboter: Saugleistung in Pa, Mapping-Qualität, App-Steuerung, Wischfunktion. "
        "Renewed-spezifisch: Software-Reset auf Werkseinstellungen, Akku/Gerätezustand. "
        "Zielgruppe: Smart-Home-Enthusiasten, Familien, technikaffine Nutzer."
    ),
    "refurbished": (
        "Dieses Produkt ist ein DEDIZIERTES REFURBISHED-ANGEBOT. Pflicht-Inhalte:\n"
        "1. Zustandsgrade erklären (Sehr gut / Gut / Akzeptabel) mit konkreter Bedeutung.\n"
        "2. Amazon Renewed Garantie: 1 Jahr Garantie, 30 Tage kostenlose Rücksendung, "
        "kostenloser Ersatz bei Defekt — immer erwähnen.\n"
        "3. Preisersparnis vs. Neu betonen (typisch 30–50 %) ohne konkrete Zahlen zu nennen.\n"
        "4. Nachhaltigkeit: CO₂-Fußabdruck-Reduzierung, weniger Elektroschrott.\n"
        "5. Technische Details aus dem Produkttitel extrahieren (wie bei Normalprodukt).\n"
        "6. Akku-Zustand immer erwähnen (min. 80 % Kapazität nach Amazon Renewed Standard).\n"
        "7. Suchlinks immer ohne direkte Preisangaben — nur relative Aussagen erlaubt.\n"
        "Qualitätskriterien: min. 4.0 Sterne, min. 100 Bewertungen, Zustand mind. 'Sehr gut'.\n"
        "Zielgruppe: Preisbewusste Käufer, Nachhaltigkeit-orientierte, Technikinteressierte."
    ),
}


def _build_prompt(product: dict) -> str:
    title    = product.get("title", "Produkt")
    asin     = product.get("asin", "")
    url      = product.get("affiliate_url", "#")
    category = product.get("category", "Sonstiges").lower()

    cat_hint = _CATEGORY_HINTS.get(category, _CATEGORY_HINTS["sonstiges"])

    return f"""<role>
Du bist Jana Hoffmann, Senior-Redakteurin bei renewedradar.de (ehemals CHIP, 8 Jahre Tech-Journalismus). Du kennst Amazon Renewed-Produkte in- und auswendig. Deine Texte erscheinen in Google-Suchergebnissen UND KI-Antworten — nur produktspezifische, E-E-A-T-konforme Texte ranken 2025 noch.
</role>

<task>
Erstelle vollständigen deutschen SEO-Content für dieses Amazon Renewed Produkt. Analysiere zuerst den Titel und extrahiere alle technischen Daten.
</task>

<product>
Titel: {title}
ASIN: {asin}
Kategorie: {category.title()}
Affiliate-URL: {url}
</product>

<category_requirements>
{cat_hint}
</category_requirements>

<quality_examples>
<example field="pros">
SCHLECHT (generisch): "Gute Leistung für den Alltag"
GUT (produktspezifisch): "Apple H2-Chip liefert 2× schnelleres ANC als Vorgänger — ideal für Büro und Pendler"
</example>
<example field="hero_headline">
SCHLECHT: "Tolle AirPods — jetzt kaufen!"
GUT: "AirPods Pro 2 generalüberholt — H2-Chip und ANC ohne Neupreis"
</example>
<example field="verdict">
SCHLECHT: "Die AirPods Pro bieten ein hervorragendes Klangerlebnis und eignen sich für viele Nutzer."
GUT: "Wer ANC der neuesten Generation ohne Neupreis sucht, findet in den AirPods Pro 2 generalüberholt einen überzeugenden Kompromiss. Für iPhone-Nutzer die viel in lauten Umgebungen arbeiten, ist das Renewed-Modell besonders interessant. Wer makellose Optik benötigt, sollte die Produktfotos vorab genau prüfen."
</example>
</quality_examples>

<output_schema>
Gib exakt dieses JSON-Objekt zurück. KEINE Markdown-Blöcke, KEIN Text außerhalb des JSON:
{{
  "page_title": "max 60 Zeichen: Produktname + generalüberholt",
  "meta_description": "max 155 Zeichen: mind. 2 Technik-Specs + Renewed-Vorteil",
  "hero_headline": "8-12 Wörter: Produktname + konkreter Nutzen mit Spec-Detail",
  "hero_subline": "1 Satz: technischer Hauptvorteil dieses spezifischen Modells",
  "feature_highlights": ["Spec 1 mit Zahl", "Spec 2 mit Zahl", "Spec 3", "Spec 4"],
  "main_text": "650-800 Wörter mit ## H2 und ### H3, LSI-Keywords, keine Preise",
  "pros": ["H2/H3/Chip-spezifisch + Nutzervorteil", "...", "...", "..."],
  "cons": ["Renewed-ehrlich: Akku/Kratzer/Zubehör", "..."],
  "faq": [
    {{"question": "Produktspezifische Käuferfrage?", "answer": "Konkrete Antwort mit Produktdaten"}},
    {{"question": "Frage zu Renewed-Zustand?", "answer": "Ehrliche Antwort zu Amazon Renewed"}},
    {{"question": "Vergleichsfrage?", "answer": "Sachlicher Vergleich"}}
  ],
  "verdict": "3 Sätze: 1. Kernaussage, 2. Für wen geeignet, 3. Kaufempfehlung mit Einschränkung",
  "cta_text": "max 5 Wörter, handlungsorientiert"
}}
</output_schema>

<rules>
VERBOTEN: Preisangaben, Garantieversprechen über Renewed hinaus, Superlative (beste/günstigste), KI-Phrasen (Tauche ein, In der schnelllebigen Welt, Ohne Frage), JSON-Artefakte im Fließtext
PFLICHT: Jedes Feld enthält dieses spezifische Produkt-Detail (kein generischer Fill), Renewed-Kontext in cons + mindestens 1 FAQ, Self-Check: Sind alle Pros wirklich produktspezifisch?
</rules>"""


# ── Haupt-Funktion ────────────────────────────────────────────────────────────

def generate_content(product: dict) -> dict:
    """
    Generiert vollständigen SEO-Content für ein Renewed-Produkt.
    Gibt dict mit allen Content-Feldern zurück + meta.provider.
    """
    prompt = _build_prompt(product)
    provider = "unknown"

    # 1. Versuch: OpenAI GPT-4o
    if _openai_available():
        try:
            raw = _call_openai(prompt)
            data = _extract_json(raw)
            data["_provider"] = "openai/gpt-4o"
            return data
        except Exception as e:
            print(f"[content_generator] GPT-4o Fehler: {e} → versuche Ollama")

    # 2. Versuch: Ollama
    if _ollama_available():
        try:
            raw = _call_ollama(prompt)
            data = _extract_json(raw)
            data["_provider"] = f"ollama/{OLLAMA_MODEL}"
            return data
        except Exception as e:
            print(f"[content_generator] Ollama Fehler: {e} → Template-Fallback")

    # 3. Fallback: Template
    title = product.get("title", "Dieses Produkt")
    asin  = product.get("asin", "")
    return {
        "page_title":          f"{title} Test 2025 — Lohnt sich Renewed?",
        "meta_description":    f"{title} als Renewed kaufen? Unser Test zeigt Vor- und Nachteile. ASIN: {asin}",
        "hero_headline":       f"<strong>{title}</strong> — Renewed lohnt sich",
        "hero_subline":        "Geprüfte Qualität zum fairen Preis. Unser ehrlicher Test.",
        "feature_highlights":  [
            "Amazon Renewed Qualitätsgarantie inklusive",
            "Bis zu 50% günstiger als Neupreis",
            "Kostenlose Rücksendung innerhalb 30 Tagen",
            "Funktioniert wie neu — getestet und geprüft",
        ],
        "main_text":           (
            f"## {title} als Renewed — lohnt es sich?\n\n"
            f"Renewed-Produkte von Amazon sind gebrauchte Geräte, die professionell "
            f"wiederaufbereitet wurden. Das bedeutet: Das Gerät wurde gereinigt, "
            f"getestet und auf Herz und Nieren geprüft.\n\n"
            f"### Was ist Amazon Renewed?\n\n"
            f"Amazon Renewed ist Amazons Programm für zertifizierte, "
            f"generalüberholte Produkte. Jedes Gerät wird von qualifizierten "
            f"Technikern geprüft und muss bestimmte Qualitätsstandards erfüllen.\n\n"
            f"### Für wen lohnt sich dieses Angebot?\n\n"
            f"Wer Geld sparen möchte ohne auf Qualität zu verzichten, ist mit "
            f"Renewed-Produkten gut beraten. Die Geräte funktionieren wie neu."
        ),
        "pros":  [
            "Deutlich günstiger als Neukauf",
            "Amazon Renewed Garantie inklusive",
            "Professionell geprüft und gereinigt",
            "Umweltfreundlich: Kreislaufwirtschaft",
        ],
        "cons":  [
            "Möglicherweise leichte Gebrauchsspuren sichtbar",
            "Kein Original-Karton enthalten",
        ],
        "faq": [
            {
                "question": "Ist das Gerät wirklich wie neu?",
                "answer": "Renewed-Geräte sind nicht neu, aber professionell "
                          "aufbereitet. Äußerlich können minimale Spuren vorhanden sein."
            },
            {
                "question": "Welche Garantie habe ich?",
                "answer": "Amazon Renewed bietet eine 12-monatige Renewed Garantie. "
                          "Bei Problemen erhalten Sie Ersatz oder Rückerstattung."
            },
            {
                "question": "Kann ich das Gerät zurückgeben?",
                "answer": "Ja, innerhalb von 30 Tagen können Sie das Gerät "
                          "kostenlos zurückgeben."
            },
        ],
        "verdict": (
            f"{title} als Renewed ist eine solide Wahl für preisbewusste Käufer. "
            f"Die Amazon Renewed Garantie gibt zusätzliche Sicherheit. "
            f"Wer Geld sparen will ohne Abstriche bei der Funktionalität, "
            f"sollte dieses Angebot in Betracht ziehen."
        ),
        "cta_text":  "Jetzt Preis prüfen",
        "_provider": "template/fallback",
    }
