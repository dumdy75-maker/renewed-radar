"""
pipeline.py  —  Renewed Radar Seiten-Pipeline
Orchestriert: product-enrich → title-resolve → content (GPT-4o)
              → quality-check → rewrite (max 2x) → render → speichern
"""
from __future__ import annotations

import asyncio
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


def _sanitize(obj):
    """Konvertiert numpy/nicht-serialisierbare Typen zu Python-nativen Typen."""
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize(v) for v in obj]
    try:
        import numpy as np
        if isinstance(obj, (np.bool_,)):
            return bool(obj)
        if isinstance(obj, (np.integer,)):
            return int(obj)
        if isinstance(obj, (np.floating,)):
            return float(obj)
        if isinstance(obj, np.ndarray):
            return obj.tolist()
    except ImportError:
        pass
    return obj

from modules.renewed_radar.content_generator import generate_content
from modules.renewed_radar.renderer import render_page
import modules.renewed_radar.quality_agent as quality_agent
import modules.renewed_radar.rewrite_agent as rewrite_agent

# Intelligentes Bild-System (Orchestrator > Fallback auf direkten image_resolver)
try:
    from core.image_system.image_orchestrator import resolve_for_pipeline as resolve_image
    _USE_ORCHESTRATOR = True
except ImportError:
    from modules.renewed_radar.image_resolver import resolve as resolve_image
    _USE_ORCHESTRATOR = False

try:
    from core.update_claude_md import run as _update_claude_md
except ImportError:
    _update_claude_md = None


def _run_async(coro):
    """Führt eine Coroutine synchron aus (kompatibel mit laufendem Event-Loop)."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop and loop.is_running():
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(asyncio.run, coro)
            return future.result()
    return asyncio.run(coro)

# ── Pfade ─────────────────────────────────────────────────────────────────────

BASE_DIR      = Path(__file__).resolve().parents[2]
PRODUCTS_FILE = BASE_DIR / "data" / "renewed_radar" / "products.json"
SITES_DIR     = BASE_DIR / "data" / "sites" / "renewed_radar"
MANIFEST_FILE = SITES_DIR / "manifest.json"
CONFIG_FILE   = Path(__file__).parent / "config.json"

AFFILIATE_TAG = "renewedradar-21"


# ── Config laden ──────────────────────────────────────────────────────────────

def _load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"affiliate_tag": AFFILIATE_TAG, "canonical_base": "https://renewedradar.de"}


# ── Amazon Affiliate Bild-URL (kostenlos, konform) ────────────────────────────

def _image_url(asin: str, tag: str) -> str:
    return (
        f"https://ws-eu.amazon-adsystem.com/widgets/q"
        f"?_encoding=UTF8&ASIN={asin}&ServiceVersion=20070822"
        f"&ID=AsinImage&WS=1&Format=SL250&tag={tag}"
    )


# ── Slug-Erzeugung ────────────────────────────────────────────────────────────

def _slugify(text: str) -> str:
    text = text.lower()
    text = re.sub(
        r"[äöüß]",
        lambda m: {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}[m.group()],
        text,
    )
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")


# ── Titel-Resolver (GPT-4o wenn Titel generisch) ─────────────────────────────

_GENERIC_PATTERNS = re.compile(
    r"^(asin\s+[A-Z0-9]+|produkt\s+[A-Z0-9]+|[A-Z0-9]{10}\s+renewed)$",
    re.IGNORECASE,
)


def _is_generic_title(title: str) -> bool:
    return bool(_GENERIC_PATTERNS.match(title.strip()))


def _resolve_title_gpt(asin: str) -> Optional[str]:
    """Fragt GPT-4o nach einem plausiblen deutschen Produktnamen für eine ASIN."""
    api_key = os.environ.get("OPENAI_API_KEY", "")
    if not api_key:
        return None
    try:
        import httpx
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": "gpt-4o",
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Du kennst Amazon-ASINs. Antworte nur mit dem Produktnamen "
                        "auf Deutsch, ohne Zusätze. Wenn du dir nicht sicher bist, "
                        "gib einen plausiblen generischen Produktnamen zurück."
                    ),
                },
                {
                    "role": "user",
                    "content": f"Was ist das Produkt mit Amazon-ASIN {asin}? "
                               f"Nur der deutsche Produktname, keine Erklärung.",
                },
            ],
            "max_tokens": 60,
            "temperature": 0,
        }
        r = httpx.post(
            "https://api.openai.com/v1/chat/completions",
            headers=headers,
            json=payload,
            timeout=20.0,
        )
        r.raise_for_status()
        name = r.json()["choices"][0]["message"]["content"].strip()
        # Sicherheits-Check: Nicht zu lang, kein ganzer Satz
        if len(name) < 100 and "\n" not in name:
            return name
    except Exception as e:
        print(f"[pipeline] Titel-Resolve für {asin} fehlgeschlagen: {e}")
    return None


# ── Produkt aus products.json laden ──────────────────────────────────────────

def _load_products() -> list:
    if not PRODUCTS_FILE.exists():
        return []
    with open(PRODUCTS_FILE, encoding="utf-8") as f:
        data = json.load(f)
    return data.get("products", [])


def _enrich_product(p: dict, cfg: dict) -> dict:
    """Normalisiert, enriched und fügt Bild-URL ein."""
    tag   = cfg.get("affiliate_tag", AFFILIATE_TAG)
    asin  = p.get("asin", "").strip().upper()
    title = p.get("title", f"Produkt {asin}")

    # Generischen Titel per GPT-4o auflösen
    if _is_generic_title(title):
        resolved = _resolve_title_gpt(asin)
        if resolved:
            print(f"[pipeline] Titel für {asin}: '{resolved}' (via GPT-4o)")
            title = resolved
        else:
            # Fallback: ASIN als Kurzform beibehalten
            title = f"Amazon Renewed {asin}"

    slug = _slugify(title) or asin.lower()

    return {
        "asin":          asin,
        "title":         title,
        "slug":          slug,
        "category":      p.get("category", "Sonstiges"),
        "locale":        "de",
        "affiliate_url": f"https://www.amazon.de/dp/{asin}?tag={tag}",
        "image_url":     _image_url(asin, tag),
        "condition":     p.get("condition", "Renewed"),
    }


# ── SEO-Felder aus Content ableiten ──────────────────────────────────────────

def _build_seo(product: dict, content: dict, cfg: dict) -> dict:
    title    = product.get("title", "")
    asin     = product.get("asin", "")
    slug     = product.get("slug", asin.lower())
    base     = cfg.get("canonical_base", "https://renewedradar.de").rstrip("/")
    return {
        "page_title":       content.get("page_title",       f"{title} Test 2025"),
        "meta_description": content.get("meta_description", f"{title} als Renewed kaufen?"),
        "keywords":         [title, "renewed", "refurbished", "amazon", asin],
        "canonical_slug":   f"/produkt/{slug}",
        "canonical_url":    f"{base}/produkt/{slug}",
    }


# ── Manifest ─────────────────────────────────────────────────────────────────

def _load_manifest() -> dict:
    if MANIFEST_FILE.exists():
        try:
            return json.loads(MANIFEST_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"pages": []}


def _save_manifest(manifest: dict) -> None:
    MANIFEST_FILE.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST_FILE.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


# ── Einzel-Pipeline ───────────────────────────────────────────────────────────

def run_pipeline(
    asin: str,
    title: Optional[str] = None,
    affiliate_tag: Optional[str] = None,
    canonical_base: Optional[str] = None,
    dry_run: bool = False,
) -> dict:
    """
    Führt die Renewed-Radar-Pipeline für eine einzelne ASIN aus.
    Gibt dict mit status, slug, path, url, provider zurück.
    """
    cfg  = _load_config()
    if affiliate_tag:
        cfg["affiliate_tag"] = affiliate_tag
    if canonical_base:
        cfg["canonical_base"] = canonical_base

    asin = asin.strip().upper()

    # Produkt aus products.json suchen, sonst Basis-Objekt
    known = {p["asin"]: p for p in _load_products()}
    raw   = known.get(asin, {"asin": asin, "title": title or f"Produkt {asin}"})
    if title:
        raw = dict(raw)
        raw["title"] = title

    product = _enrich_product(raw, cfg)
    print(f"[pipeline] ▶ {asin} — {product['title']}")

    # Schritt 2b: Unsplash-Bild (Cache aus page.json nutzen wenn vorhanden)
    existing_snapshot = {}
    existing_page = SITES_DIR / product["slug"] / "page.json"
    if existing_page.exists():
        try:
            existing_snapshot = json.loads(existing_page.read_text())
        except Exception:
            pass
    cached_img = existing_snapshot.get("image_meta")
    img_meta   = resolve_image(asin, product["title"], product["category"], cached=cached_img)
    product["image_url"]   = img_meta.get("url") or product.get("image_url", "")
    product["image_meta"]  = img_meta

    # Schritt 3: Content via GPT-4o
    content  = generate_content(product)
    provider = content.pop("_provider", "unknown")

    # Schritt 4: Quality Check
    quality = _run_async(quality_agent.run(content))
    print(f"[pipeline] QA ({quality.get('_provider','?')}): "
          f"approved={quality['approved']}  issues={len(quality['issues'])}")
    if quality["issues"]:
        for iss in quality["issues"][:3]:
            print(f"  ✗ {iss}")

    # Schritt 5: Rewrite wenn nötig (max 2 Versuche)
    qa_log = [quality]
    attempts = 0
    while not quality["approved"] and attempts < 2:
        attempts += 1
        print(f"[pipeline] Rewrite Versuch {attempts} …")
        content = _run_async(rewrite_agent.run(content, quality["suggestions"]))
        quality = _run_async(quality_agent.run(content))
        qa_log.append(quality)
        print(f"[pipeline] QA nach Rewrite: approved={quality['approved']}")

    # Interne Keys aus Content entfernen
    rewrite_meta = {
        "rewrite_attempts": attempts,
        "final_approved":   quality["approved"],
        "qa_provider":      quality.get("_provider", "?"),
        "rewrite_provider": content.pop("_rewrite_provider", None),
        "rewrite_field":    content.pop("_rewrite_field", None),
        "qa_issues":        qa_log[0].get("issues", []),
        "qa_suggestions":   qa_log[0].get("suggestions", []),
    }

    # SEO ableiten
    seo = _build_seo(product, content, cfg)

    # HTML rendern
    html = render_page(product, content, seo)

    if dry_run:
        return {
            "status":   "dry_run",
            "asin":     asin,
            "slug":     product["slug"],
            "title":    product["title"],
            "provider": provider,
            "html_len": len(html),
        }

    # Speichern: data/sites/renewed_radar/{slug}/index.html
    page_dir  = SITES_DIR / product["slug"]
    page_dir.mkdir(parents=True, exist_ok=True)
    html_path = page_dir / "index.html"
    html_path.write_text(html, encoding="utf-8")

    # JSON-Snapshot speichern
    snapshot = {
        "asin":         asin,
        "slug":         product["slug"],
        "title":        product["title"],
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "provider":     provider,
        "product":      product,
        "seo":          seo,
        "content":      content,
        "quality":      rewrite_meta,
        "image_meta":   img_meta,
    }
    (page_dir / "page.json").write_text(
        json.dumps(_sanitize(snapshot), ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # Manifest aktualisieren
    manifest = _load_manifest()
    existing = {p["asin"]: i for i, p in enumerate(manifest["pages"])}
    entry = {
        "asin":         asin,
        "slug":         product["slug"],
        "title":        product["title"],
        "path":         str(html_path.relative_to(BASE_DIR)),
        "url":          f"/sites/renewed-radar/{product['slug']}",
        "generated_at": snapshot["generated_at"],
        "provider":     provider,
    }
    if asin in existing:
        manifest["pages"][existing[asin]] = entry
    else:
        manifest["pages"].append(entry)
    _save_manifest(manifest)

    print(f"[pipeline] ✓ {asin} → {html_path}  ({provider})")

    # CLAUDE.md automatisch aktualisieren
    if _update_claude_md:
        try:
            _update_claude_md()
        except Exception as e:
            print(f"[pipeline] CLAUDE.md update übersprungen: {e}")

    return {
        "status":   "ok",
        "asin":     asin,
        "slug":     product["slug"],
        "title":    product["title"],
        "path":     str(html_path),
        "url":      f"/sites/renewed-radar/{product['slug']}",
        "provider": provider,
    }


# ── Batch-Pipeline ────────────────────────────────────────────────────────────

def run_all(dry_run: bool = False) -> list:
    """Verarbeitet alle ASINs aus products.json nacheinander."""
    products = _load_products()
    if not products:
        print("[pipeline] Keine Produkte in products.json gefunden.")
        return []

    results = []
    for p in products:
        asin = p.get("asin", "").strip().upper()
        if not asin:
            continue
        try:
            result = run_pipeline(asin, dry_run=dry_run)
            results.append(result)
        except Exception as e:
            print(f"[pipeline] FEHLER bei {asin}: {e}")
            results.append({"status": "error", "asin": asin, "error": str(e)})

    return results


# ── Parallele Pipeline ────────────────────────────────────────────────────────

def run_pipeline_parallel(
    asin: str,
    title: Optional[str] = None,
    affiliate_tag: Optional[str] = None,
    canonical_base: Optional[str] = None,
    dry_run: bool = False,
    trace_id: Optional[str] = None,
) -> dict:
    """
    Parallele Version: Content-Generierung und Bild-Auflösung laufen gleichzeitig.
    ~40-60% schneller durch parallelen IO (Unsplash + LLM gleichzeitig).
    Fällt bei Exception automatisch auf run_pipeline() zurück.
    """
    import concurrent.futures
    import time

    t_start = time.time()
    cfg = _load_config()
    if affiliate_tag:
        cfg["affiliate_tag"] = affiliate_tag
    if canonical_base:
        cfg["canonical_base"] = canonical_base

    asin = asin.strip().upper()
    known = {p["asin"]: p for p in _load_products()}
    raw   = known.get(asin, {"asin": asin, "title": title or f"Produkt {asin}"})
    if title:
        raw = dict(raw); raw["title"] = title

    product = _enrich_product(raw, cfg)
    print(f"[pipeline] ▶ {asin} — {product['title']} [parallel]")

    # Bild-Cache prüfen
    existing_page = SITES_DIR / product["slug"] / "page.json"
    cached_img = None
    if existing_page.exists():
        try:
            snap = json.loads(existing_page.read_text())
            cached_img = snap.get("image_meta")
        except Exception:
            pass

    # ── Parallele Phase: Image + Content gleichzeitig ──────────────────────
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            future_img     = pool.submit(
                resolve_image, asin, product["title"], product["category"], cached_img
            )
            future_content = pool.submit(generate_content, product)
            img_meta = future_img.result(timeout=120)
            content  = future_content.result(timeout=300)
    except Exception as e:
        print(f"[pipeline] Parallel-Fehler, Fallback sequential: {e}")
        img_meta = resolve_image(asin, product["title"], product["category"], cached_img)
        content  = generate_content(product)

    t_parallel = round(time.time() - t_start, 2)
    print(f"[pipeline] ✓ Content+Image parallel in {t_parallel}s")

    # ── Sequenzielle Phase: Quality, Rewrite, Render, Save ─────────────────
    product["image_url"]  = img_meta.get("url") or product.get("image_url", "")
    product["image_meta"] = img_meta

    provider = content.pop("_provider", "unknown")

    quality  = _run_async(quality_agent.run(content))
    print(f"[pipeline] QA: approved={quality['approved']}  issues={len(quality['issues'])}")

    qa_log   = [quality]
    attempts = 0
    while not quality["approved"] and attempts < 2:
        attempts += 1
        content  = _run_async(rewrite_agent.run(content, quality["suggestions"]))
        quality  = _run_async(quality_agent.run(content))
        qa_log.append(quality)

    rewrite_meta = {
        "rewrite_attempts":  attempts,
        "final_approved":    quality["approved"],
        "qa_provider":       quality.get("_provider", "?"),
        "rewrite_provider":  content.pop("_rewrite_provider", None),
        "rewrite_field":     content.pop("_rewrite_field", None),
        "qa_issues":         qa_log[0].get("issues", []),
        "qa_suggestions":    qa_log[0].get("suggestions", []),
        "parallel_time_s":   t_parallel,
        "trace_id":          trace_id,
    }

    seo  = _build_seo(product, content, cfg)
    html = render_page(product, content, seo)

    if dry_run:
        return {
            "status": "dry_run", "asin": asin, "slug": product["slug"],
            "title": product["title"], "provider": provider, "html_len": len(html),
        }

    page_dir = SITES_DIR / product["slug"]
    page_dir.mkdir(parents=True, exist_ok=True)
    (page_dir / "index.html").write_text(html, encoding="utf-8")

    snapshot = {
        "asin":         asin,
        "slug":         product["slug"],
        "title":        product["title"],
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "provider":     provider,
        "product":      product,
        "seo":          seo,
        "content":      content,
        "quality":      rewrite_meta,
        "image_meta":   img_meta,
        "trace_id":     trace_id,
    }
    (page_dir / "page.json").write_text(
        json.dumps(_sanitize(snapshot), ensure_ascii=False, indent=2), encoding="utf-8"
    )

    manifest = _load_manifest()
    existing = {p["asin"]: i for i, p in enumerate(manifest["pages"])}
    entry = {
        "asin":         asin,
        "slug":         product["slug"],
        "title":        product["title"],
        "path":         str((page_dir / "index.html").relative_to(BASE_DIR)),
        "url":          f"/sites/renewed-radar/{product['slug']}",
        "generated_at": snapshot["generated_at"],
        "provider":     provider,
    }
    if asin in existing:
        manifest["pages"][existing[asin]] = entry
    else:
        manifest["pages"].append(entry)
    _save_manifest(manifest)

    total_s = round(time.time() - t_start, 1)
    print(f"[pipeline] ✓ {asin} → {page_dir / 'index.html'}  ({provider}) [{total_s}s total]")

    if _update_claude_md:
        try:
            _update_claude_md()
        except Exception as e:
            print(f"[pipeline] CLAUDE.md update übersprungen: {e}")

    return {
        "status":          "ok",
        "asin":            asin,
        "slug":            product["slug"],
        "title":           product["title"],
        "path":            str(page_dir / "index.html"),
        "url":             f"/sites/renewed-radar/{product['slug']}",
        "provider":        provider,
        "trace_id":        trace_id,
        "parallel_time_s": t_parallel,
        "total_time_s":    total_s,
    }


# ── CLI ───────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry  = "--dry-run" in sys.argv
    if args:
        for a in args:
            print(json.dumps(run_pipeline(a, dry_run=dry), ensure_ascii=False, indent=2))
    else:
        print(json.dumps(run_all(dry_run=dry), ensure_ascii=False, indent=2))
