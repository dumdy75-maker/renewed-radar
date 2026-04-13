"""
image_resolver.py  —  Holt Produktbilder für renewedradar.de

Reihenfolge:
  1. Google Imagen 4 Fast  (GOOGLE_API_KEY in .env)  — $0.02/Bild, höchste Qualität
  2. FLUX.1-schnell via HuggingFace  (HF_TOKEN in .env)
  3. Unsplash API als Fallback  (UNSPLASH_ACCESS_KEY in .env)

Unsplash-Lizenz: Attribution PFLICHT (nur wenn Unsplash genutzt wird).
"""
from __future__ import annotations

import os
import re
import threading
import time
from pathlib import Path
from typing import Optional

import httpx

# Serialisiert Imagen-Calls: max 1 gleichzeitig + 6s Pause → ~10 req/min
_imagen_lock = threading.Lock()
_IMAGEN_DELAY = 6.0

try:
    from dotenv import load_dotenv
    _env = Path(__file__).resolve().parents[2] / ".env"
    if _env.exists():
        load_dotenv(_env, override=False)
except ImportError:
    pass

# ── Konfiguration ─────────────────────────────────────────────────────────────

UNSPLASH_API  = "https://api.unsplash.com/search/photos"
UTM_SUFFIX    = "?utm_source=renewedradar&utm_medium=referral"
FLUX_MODEL    = "black-forest-labs/FLUX.1-schnell"
FLUX_API_URL  = f"https://router.huggingface.co/hf-inference/models/{FLUX_MODEL}"
IMAGEN_URL    = "https://generativelanguage.googleapis.com/v1beta/models/imagen-4.0-fast-generate-001:predict"


# ── Google Imagen 4 Fast ──────────────────────────────────────────────────────

def _imagen_prompt(title: str, category: str) -> str:
    cat = category.lower()
    t   = title.lower()

    if "airpods" in t or "earbuds" in t or "in-ear" in t:
        return f"Professional product photo of {title}, clean white background, studio lighting, earbuds TWS case open, commercial photography, 1:1 square"
    if "macbook" in t or ("apple" in t and "laptop" in t):
        return f"Professional product photo of {title}, white marble desk, soft natural light, minimal setup, premium laptop photography, 1:1 square"
    if "iphone" in t or ("apple" in t and "smartphone" in t):
        return f"Professional product photo of {title}, dark titanium surface, dramatic side lighting, premium smartphone photography, 1:1 square"
    if "ipad" in t or "tablet" in t:
        return f"Professional product photo of {title}, clean marble surface, soft natural light, premium tablet photography, 1:1 square"
    if "watch" in t or "smartwatch" in t or "garmin" in t:
        return f"Professional product photo of {title}, dark background with subtle reflections, cinematic studio lighting, premium smartwatch photography, 1:1 square"
    if any(k in t for k in ["kopfhörer", "headphones", "over-ear", "bose", "sony wh"]):
        return f"Professional product photo of {title}, dark dramatic background, spotlight from above, luxury headphones photography, cinematic, 1:1 square"
    if any(k in t for k in ["laptop", "notebook", "thinkpad", "elitebook"]):
        return f"Professional product photo of {title}, dark UI dashboard on screen, modern desk setup, tech photography, 1:1 square"
    if any(k in t for k in ["roborock", "roomba", "eufy", "saugroboter"]):
        return f"Professional product photo of {title}, clean white floor, minimalist home setting, robot vacuum photography, 1:1 square"
    if any(k in t for k in ["echo", "alexa", "nest", "smart speaker"]):
        return f"Professional product photo of {title}, cozy living room shelf, warm ambient light, smart home lifestyle photography, 1:1 square"

    cat_map = {
        "laptop":     f"Professional product photo of {title}, clean white desk, minimal workspace, soft natural light, premium tech photography, 1:1 square",
        "smartphone": f"Professional product photo of {title}, dark surface, dramatic lighting, premium smartphone photography, metallic finish, 1:1 square",
        "audio":      f"Professional product photo of {title}, dark background, spotlight effect, premium audio product photography, cinematic, 1:1 square",
        "wearables":  f"Professional product photo of {title}, dark background, subtle reflections, premium smartwatch photography, 1:1 square",
        "smart home": f"Professional product photo of {title}, warm home setting, ambient light, lifestyle photography, 1:1 square",
        "tablet":     f"Professional product photo of {title}, white marble surface, natural light, premium tablet photography, 1:1 square",
    }
    return cat_map.get(cat, f"Professional product photo of {title}, clean white background, studio lighting, sharp details, high quality, 1:1 square")


def _call_imagen(title: str, category: str, save_path: Path) -> Optional[dict]:
    """Generiert Produktbild mit Google Imagen 4 Fast (serialisiert, Rate-Limit-sicher)."""
    import base64
    api_key = os.environ.get("GOOGLE_API_KEY", "").strip()
    if not api_key:
        return None
    prompt = _imagen_prompt(title, category)
    with _imagen_lock:
        time.sleep(_IMAGEN_DELAY)  # Rate-limit: ~10 req/min
        try:
            r = httpx.post(
                f"{IMAGEN_URL}?key={api_key}",
                json={"instances": [{"prompt": prompt}], "parameters": {"sampleCount": 1, "aspectRatio": "1:1"}},
                timeout=30.0,
            )
            if r.status_code in (400, 403):
                print(f"[image_resolver] Imagen {r.status_code}: {r.text[:150]}")
                return None
            r.raise_for_status()
            preds = r.json().get("predictions", [])
            if not preds or not preds[0].get("bytesBase64Encoded"):
                return None
            img_bytes = base64.b64decode(preds[0]["bytesBase64Encoded"])
            if len(img_bytes) < 1000:
                return None
            save_path.parent.mkdir(parents=True, exist_ok=True)
            save_path.write_bytes(img_bytes)
            slug    = save_path.parent.name
            img_url = f"/produkt/{slug}/product.jpg"
            print(f"[image_resolver] Imagen ✓ {title[:40]} → {len(img_bytes)//1024} KB")
            return {"url": img_url, "thumb_url": img_url, "local_path": str(save_path),
                    "photographer_name": "", "photographer_url": "", "unsplash_photo_url": "",
                    "keyword": prompt, "source": "imagen", "attribution_html": ""}
        except Exception as e:
            print(f"[image_resolver] Imagen fehlgeschlagen: {e}")
            return None


# ── FLUX.1-schnell ────────────────────────────────────────────────────────────

def _call_flux(title: str, save_path: Path) -> Optional[dict]:
    """Generiert Produktbild mit FLUX.1-schnell via HuggingFace."""
    hf_token = os.environ.get("HF_TOKEN", "").strip()
    if not hf_token:
        return None
    prompt = f"Product photography of {title}, clean white background, professional lighting, sharp details, commercial style"
    try:
        r = httpx.post(
            FLUX_API_URL,
            headers={"Authorization": f"Bearer {hf_token}", "Content-Type": "application/json"},
            json={"inputs": prompt},
            timeout=90.0,
        )
        r.raise_for_status()
        if "image" not in r.headers.get("content-type", "") or len(r.content) < 500:
            return None
        save_path.parent.mkdir(parents=True, exist_ok=True)
        save_path.write_bytes(r.content)
        slug    = save_path.parent.name
        img_url = f"/produkt/{slug}/product.jpg"
        print(f"[image_resolver] FLUX ✓ {title[:40]} → {len(r.content)//1024} KB")
        return {"url": img_url, "thumb_url": img_url, "local_path": str(save_path),
                "photographer_name": "", "photographer_url": "", "unsplash_photo_url": "",
                "keyword": prompt, "source": "flux", "attribution_html": ""}
    except Exception as e:
        print(f"[image_resolver] FLUX fehlgeschlagen: {e}")
        return None


# ── Keyword-Mapping ───────────────────────────────────────────────────────────

def _keyword(title: str, category: str) -> str:
    """Wählt den besten Suchbegriff für ein Produkt."""
    t = title.lower()

    if "airpods"   in t: return "apple airpods earbuds"
    if "macbook"   in t: return "apple macbook laptop"
    if "iphone"    in t: return "apple iphone smartphone"
    if "ipad"      in t: return "apple ipad tablet"
    if "apple watch" in t: return "apple watch smartwatch"
    if "garmin"    in t: return "garmin smartwatch sport"
    if "soundcore" in t or "anker" in t: return "bluetooth headphones"
    if "thinkpad"  in t: return "lenovo laptop business"
    if "elitebook" in t or ("hp" in t and "laptop" in t): return "hp laptop business"
    if "roborock"  in t or "eufy" in t or "saugrobot" in t: return "robot vacuum cleaner"

    # Kategorie-Fallback
    cat = category.lower()
    if cat == "laptop":     return "laptop computer"
    if cat == "smartphone": return "smartphone iphone apple"
    if cat == "smart home": return "smart home alexa device"
    if cat == "tablet":     return "tablet computer"
    if cat == "audio":      return "headphones music"
    if cat == "wearables":  return "smartwatch"
    return "modern technology"


# ── Unsplash API ──────────────────────────────────────────────────────────────

def _fetch_unsplash(keyword: str) -> Optional[dict]:
    """
    Sucht ein Bild auf Unsplash.
    Gibt dict zurück: {url, thumb_url, photographer_name, photographer_url}
    oder None bei Fehler.
    """
    api_key = os.environ.get("UNSPLASH_ACCESS_KEY", "").strip()
    if not api_key:
        return None

    try:
        r = httpx.get(
            UNSPLASH_API,
            params={
                "query":       keyword,
                "per_page":    1,
                "orientation": "squarish",
                "content_filter": "high",
            },
            headers={"Authorization": f"Client-ID {api_key}"},
            timeout=10.0,
        )
        r.raise_for_status()
        results = r.json().get("results", [])
        if not results:
            return None

        photo = results[0]
        urls  = photo.get("urls", {})
        user  = photo.get("user", {})

        photographer_name = user.get("name", "Unsplash")
        photographer_link = user.get("links", {}).get("html", "https://unsplash.com")
        photographer_url  = f"{photographer_link}{UTM_SUFFIX}"

        return {
            "url":               urls.get("regular") or urls.get("small"),
            "thumb_url":         urls.get("small")   or urls.get("thumb"),
            "photographer_name": photographer_name,
            "photographer_url":  photographer_url,
            "unsplash_photo_url": f"{photo.get('links',{}).get('html','https://unsplash.com')}{UTM_SUFFIX}",
            "keyword":           keyword,
        }
    except Exception as e:
        print(f"[image_resolver] Unsplash-Fehler für '{keyword}': {e}")
        return None


# ── Attribution HTML ──────────────────────────────────────────────────────────

def attribution_html(img_meta: dict) -> str:
    """Pflicht-Attribution nach Unsplash-Lizenz."""
    name = img_meta.get("photographer_name", "Unsplash")
    purl = img_meta.get("photographer_url", "https://unsplash.com")
    photo_url = img_meta.get("unsplash_photo_url", "https://unsplash.com")
    return (
        f'<span class="text-xs text-on-surface-variant">'
        f'Foto: <a href="{purl}" target="_blank" rel="noopener" '
        f'class="hover:underline">{name}</a> auf '
        f'<a href="{photo_url}" target="_blank" rel="noopener" '
        f'class="hover:underline">Unsplash</a>'
        f'</span>'
    )


# ── Haupt-Funktion ────────────────────────────────────────────────────────────

def resolve(
    asin: str,
    title: str,
    category: str,
    cached: Optional[dict] = None,
    save_dir: Optional[Path] = None,
    force: bool = False,
) -> dict:
    """
    Gibt Image-Metadaten zurück.
    Reihenfolge: Google Imagen → FLUX.1-schnell → Unsplash

    Args:
        save_dir: Verzeichnis für lokal generierte Bilder (Imagen/FLUX)
        force:    Cache ignorieren, Bild neu generieren

    Returns:
        {
          "url": str,           # Bild-URL für <img src>
          "thumb_url": str,
          "photographer_name": str,
          "photographer_url": str,
          "unsplash_photo_url": str,
          "keyword": str,
          "source": "imagen" | "flux" | "unsplash" | "fallback",
          "attribution_html": str,
        }
    """
    # Cache-Hit (nur für generierte Bilder wenn force=False)
    if not force and cached and cached.get("url"):
        src = cached.get("source", "")
        if src in ("imagen", "flux"):
            return dict(cached)
        if src == "unsplash":
            result = dict(cached)
            result["attribution_html"] = attribution_html(cached)
            return result

    keyword = _keyword(title, category)

    # 1. Google Imagen 4 Fast
    if save_dir:
        save_path = Path(save_dir) / "product.jpg"
        img = _call_imagen(title, category, save_path)
        if img:
            img["keyword"] = keyword
            return img

        # 2. FLUX.1-schnell
        img = _call_flux(title, save_path)
        if img:
            img["keyword"] = keyword
            return img

    # 3. Unsplash
    img = _fetch_unsplash(keyword)
    if img:
        img["source"]           = "unsplash"
        img["attribution_html"] = attribution_html(img)
        print(f"[image_resolver] ✓ {asin} → Unsplash '{keyword}' ({img['photographer_name']})")
        return img

    # Fallback
    print(f"[image_resolver] ✗ {asin} → Fallback (kein Bild)")
    return {
        "url":               "",
        "thumb_url":         "",
        "photographer_name": "",
        "photographer_url":  "",
        "unsplash_photo_url": "",
        "keyword":           keyword,
        "source":            "fallback",
        "attribution_html":  "",
    }
