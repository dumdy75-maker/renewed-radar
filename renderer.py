"""
renderer.py  —  Multi-Site Template Renderer
Liest HTML-Templates und ersetzt __PLACEHOLDER__ Variablen.
Theme (Farben, Fonts, Site-Name) kommt aus theme.json — austauschbar pro Site.
"""
from __future__ import annotations

import json
import re
from datetime import date
from html import escape
from pathlib import Path
from typing import Any

TEMPLATES_DIR = Path(__file__).parent / "templates"
THEME_FILE    = Path(__file__).parent / "theme.json"

# ── Theme laden ───────────────────────────────────────────────────────────────

def _load_theme(theme_path: Path | None = None) -> dict:
    """Lädt theme.json aus dem Modul-Verzeichnis (oder übergebenen Pfad)."""
    path = theme_path or THEME_FILE
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    # Minimales Fallback-Theme
    return {
        "site_name": "MySite", "site_domain": "example.com",
        "affiliate_tag": "tag-21", "tagline": "",
        "colors": {"primary": "#00342b", "primary-container": "#004d40",
                   "primary-fixed": "#afefdd", "primary-fixed-dim": "#94d3c1",
                   "on-primary": "#ffffff", "on-primary-container": "#7ebdac",
                   "on-primary-fixed": "#00201a", "surface": "#f8f9fa",
                   "surface-container-low": "#f3f4f5", "surface-container": "#edeeef",
                   "surface-container-lowest": "#ffffff", "on-surface": "#191c1d",
                   "on-surface-variant": "#3f4945", "outline": "#707975",
                   "outline-variant": "#bfc9c4", "background": "#f8f9fa"},
        "fonts": {"headline": "Manrope", "body": "Inter", "label": "Inter"},
        "font_weights": {"headline": "600;700;800", "body": "400;500;600;700"},
    }

_THEME_CACHE: dict | None = None

def _theme() -> dict:
    global _THEME_CACHE
    if _THEME_CACHE is None:
        _THEME_CACHE = _load_theme()
    return _THEME_CACHE


def _theme_vars() -> dict:
    """Gibt alle Template-Platzhalter zurück die aus theme.json kommen."""
    t = _theme()
    colors = t.get("colors", {})
    fonts  = t.get("fonts", {})
    fw     = t.get("font_weights", {})

    # Tailwind colors JSON-Block
    tw_colors = json.dumps(colors, ensure_ascii=False)

    # Tailwind fontFamily JSON-Block
    hl  = fonts.get("headline", "Manrope")
    bd  = fonts.get("body", "Inter")
    lbl = fonts.get("label", bd)
    tw_fonts = json.dumps({"headline": [hl], "body": [bd], "label": [lbl]}, ensure_ascii=False)

    # Google Fonts URL
    hl_w = fw.get("headline", "600;700;800").replace(";", ";")
    bd_w = fw.get("body", "400;500;600;700").replace(";", ";")
    fonts_url = (
        f"https://fonts.googleapis.com/css2?family={bd.replace(' ', '+')}:wght@{bd_w}"
        f"&family={hl.replace(' ', '+')}:wght@{hl_w}&display=swap"
    )

    # CTA Glow aus primary-Farbe ableiten
    primary_hex = colors.get("primary", "#00342b").lstrip("#")
    r = int(primary_hex[0:2], 16)
    g = int(primary_hex[2:4], 16)
    b = int(primary_hex[4:6], 16)
    cta_glow = f"rgba({r}, {g}, {b}, 0.3)"

    return {
        "SITE_NAME":        escape(t.get("site_name", "MySite")),
        "SITE_DOMAIN":      escape(t.get("site_domain", "example.com")),
        "SITE_TAGLINE":     escape(t.get("tagline", "")),
        "AFFILIATE_TAG":    escape(t.get("affiliate_tag", "")),
        "FONTS_URL":        fonts_url,
        "TAILWIND_COLORS":  tw_colors,
        "TAILWIND_FONTS":   tw_fonts,
        "CTA_GLOW":         cta_glow,
    }


# ── Template laden ────────────────────────────────────────────────────────────

def _load_template(name: str) -> str:
    path = TEMPLATES_DIR / name
    if not path.exists():
        raise FileNotFoundError(f"Template nicht gefunden: {path}")
    return path.read_text(encoding="utf-8")


def _fill(template: str, vars: dict) -> str:
    """Ersetzt alle __KEY__ Platzhalter im Template.
    Theme-Variablen (SITE_NAME, TAILWIND_COLORS etc.) werden automatisch ergänzt."""
    # Erst Theme-Vars, dann seitenspezifische Vars (können Theme überschreiben)
    merged = {**_theme_vars(), **vars}
    for key, value in merged.items():
        template = template.replace(f"__{key}__", str(value) if value is not None else "")
    return template


# ── Hilfsfunktionen ───────────────────────────────────────────────────────────

def _e(v: Any) -> str:
    return escape(str(v or ""))


_JSON_ARTIFACT_RE = re.compile(
    r'^"[a-z_]+":\s*[\["{]',  # z.B. "cta_text": "..." oder "pros": [
)

def _main_text_html(main_text: str) -> str:
    """Konvertiert Markdown-ähnlichen Text (## H2, ### H3, **bold**) zu HTML
    im RenewedRadar Prose-Stil. Filtert JSON-Artefakte die GPT manchmal ans Ende hängt."""
    lines = []
    for line in main_text.split("\n"):
        line = line.strip()
        if not line:
            continue
        # JSON-Artefakte überspringen (z.B. "cta_text": "Jetzt kaufen")
        if _JSON_ARTIFACT_RE.match(line):
            continue
        if line.startswith("### "):
            lines.append(
                f'<h3 class="font-headline text-xl font-bold text-primary mt-8 mb-3">'
                f'{_e(line[4:])}</h3>'
            )
        elif line.startswith("## "):
            lines.append(
                f'<h2 class="font-headline text-2xl font-bold text-primary mt-10 mb-4 tracking-tight">'
                f'{_e(line[3:])}</h2>'
            )
        else:
            line_html = re.sub(
                r'\*\*(.+?)\*\*',
                lambda m: f'<strong class="font-semibold text-on-surface">{_e(m.group(1))}</strong>',
                line,
            )
            lines.append(
                f'<p class="text-on-surface-variant leading-relaxed mb-4 text-base">'
                f'{line_html}</p>'
            )
    return "\n".join(lines)


def _feature_chips(highlights: list) -> str:
    chips = []
    for h in highlights[:4]:
        chips.append(
            f'<span class="inline-flex items-center gap-1.5 px-3 py-1.5 bg-surface-container '
            f'text-on-surface-variant rounded-full text-xs font-medium font-label">'
            f'<span class="w-1.5 h-1.5 rounded-full bg-primary-fixed-dim"></span>'
            f'{_e(h)}</span>'
        )
    return "\n".join(chips)


def _feature_cards(highlights: list) -> str:
    icons = ["stars", "speed", "shield", "eco"]
    cards = []
    for i, text in enumerate(highlights[:4]):
        icon = icons[i % len(icons)]
        cards.append(
            f'<div class="bg-surface-container-lowest rounded-xl p-6 shadow-sm '
            f'hover:shadow-md transition-all duration-300 hover:-translate-y-1">'
            f'<div class="w-10 h-10 rounded-full bg-primary-fixed flex items-center justify-center mb-4">'
            f'<span class="material-symbols-outlined text-primary text-lg">{icon}</span>'
            f'</div>'
            f'<p class="text-on-surface text-sm leading-relaxed font-medium">{_e(text)}</p>'
            f'</div>'
        )
    return "\n".join(cards)


_PROS_FALLBACK = [
    "Deutlich günstiger als Neukauf",
    "Amazon Renewed Garantie inklusive",
    "Professionell geprüft und gereinigt",
    "Umweltfreundlich: Ressourcen schonen",
]
_CONS_FALLBACK = [
    "Möglicherweise leichte Gebrauchsspuren",
    "Kein Original-Karton enthalten",
]


def _pros_html(pros: list) -> str:
    items = []
    for p in (pros or _PROS_FALLBACK):
        items.append(
            f'<li class="flex items-start gap-3 text-sm text-on-surface-variant">'
            f'<span class="material-symbols-outlined text-emerald-600 text-base mt-0.5 flex-shrink-0">check_circle</span>'
            f'<span>{_e(p)}</span></li>'
        )
    return "\n".join(items)


def _cons_html(cons: list) -> str:
    items = []
    for c in (cons or _CONS_FALLBACK):
        items.append(
            f'<li class="flex items-start gap-3 text-sm text-on-surface-variant">'
            f'<span class="material-symbols-outlined text-zinc-400 text-base mt-0.5 flex-shrink-0">remove_circle</span>'
            f'<span>{_e(c)}</span></li>'
        )
    return "\n".join(items)


def _faq_html(faqs: list) -> str:
    items = []
    for faq in faqs:
        q = _e(faq.get("question", ""))
        a = _e(faq.get("answer", ""))
        items.append(
            f'<details class="border border-outline-variant rounded-xl overflow-hidden">'
            f'<summary class="flex justify-between items-center px-6 py-5 cursor-pointer '
            f'hover:bg-surface-container-low transition-colors">'
            f'<span class="font-medium text-on-surface">{q}</span>'
            f'<span class="material-symbols-outlined text-on-surface-variant faq-icon flex-shrink-0 ml-4">add</span>'
            f'</summary>'
            f'<div class="px-6 pb-5 text-on-surface-variant text-sm leading-relaxed border-t border-outline-variant/30 pt-4">'
            f'{a}</div>'
            f'</details>'
        )
    return "\n".join(items)


def _schema_product(product: dict, seo: dict) -> str:
    return json.dumps({
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "Product",
                "name": product.get("title", ""),
                "description": seo.get("meta_description", ""),
                "sku": product.get("asin", ""),
                "brand": {"@type": "Brand", "name": "Amazon Renewed"},
                "offers": {
                    "@type": "Offer",
                    "url": product.get("affiliate_url", ""),
                    "priceCurrency": "EUR",
                    "availability": "https://schema.org/InStock",
                    "seller": {"@type": "Organization", "name": "Amazon"}
                }
            },
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": _theme().get("site_name",""), "item": f"https://{_theme().get('site_domain','')}"},
                    {"@type": "ListItem", "position": 2, "name": product.get("category", ""), "item": f"https://{_theme().get('site_domain','')}/kategorie/{product.get('category_slug', '')}"},
                    {"@type": "ListItem", "position": 3, "name": product.get("title", "")}
                ]
            }
        ]
    }, ensure_ascii=False, indent=2)


def _schema_category(category: str, url: str, description: str) -> str:
    return json.dumps({
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": f"Generalüberholte {category} — {_theme().get('site_name', '')}",
        "description": description,
        "url": url
    }, ensure_ascii=False, indent=2)


def _product_card_html(p: dict) -> str:
    """Rendert eine Produkt-Karte für die Kategorie-Seite."""
    asin    = _e(p.get("asin", ""))
    title   = _e(p.get("title", ""))
    url     = _e(p.get("affiliate_url", "#"))
    img     = _e(p.get("image_url", ""))
    slug    = p.get("slug", asin.lower())
    cond    = _e(p.get("condition", "Renewed"))

    return (
        f'<div class="group bg-surface-container-lowest rounded-xl overflow-hidden '
        f'transition-all duration-500 hover:shadow-[0_40px_80px_rgba(0,52,43,0.12)] '
        f'hover:-translate-y-2 flex flex-col" data-asin="{asin}">'
        f'<div class="bg-surface-container-low overflow-hidden relative">'
        f'<a href="/produkt/{slug}/">'
        f'<img alt="{title}" class="transition-transform duration-700 group-hover:scale-105" '
        f'src="{img}" style="width:100%; height:200px; object-fit:cover; display:block; cursor:pointer;" '
        f'referrerpolicy="no-referrer-when-downgrade" '
        f'onerror="this.style.opacity=\'0.2\'"/>'
        f'</a>'
        f'<div class="absolute top-3 left-3">'
        f'<span class="px-3 py-1 bg-primary-fixed text-on-primary-fixed text-[10px] '
        f'font-bold uppercase tracking-wider rounded-full">{cond}</span>'
        f'</div>'
        f'</div>'
        f'<div class="p-6 flex flex-col flex-grow">'
        f'<h3 class="font-headline font-bold text-primary mb-3 line-clamp-2 leading-snug">'
        f'<a href="/produkt/{slug}" class="hover:underline">{title}</a></h3>'
        f'<a class="mt-auto block w-full py-3 px-4 bg-primary text-on-primary text-center '
        f'rounded-lg font-bold text-sm transition-all duration-300 hover:bg-primary-container cta-glow" '
        f'href="{url}" rel="nofollow noopener sponsored" target="_blank">'
        f'Bei Amazon ansehen</a>'
        f'</div>'
        f'</div>'
    )


# ── Kategorie-Icon Mapping ────────────────────────────────────────────────────

CATEGORY_ICONS = {
    "laptop":     "laptop_mac",
    "smartphone": "smartphone",
    "tablet":     "tablet_mac",
    "audio":      "headphones",
    "wearables":  "watch",
    "sonstiges":  "devices_other",
}

CATEGORY_DESCRIPTIONS = {
    "laptop":    "Generalüberholte Laptops von Apple, Lenovo, HP und mehr. Professionell geprüft, zurückgesetzt und bereit für den Einsatz.",
    "smartphone":"Zertifizierte gebrauchte Smartphones — iPhone, Samsung & Co. Mit Amazon Renewed Garantie.",
    "tablet":    "Refurbished Tablets für Schule, Arbeit und Freizeit. iPad und mehr zu fairen Preisen.",
    "audio":     "Generalüberholte Kopfhörer, Lautsprecher und Audio-Equipment. Volle Funktionalität zum reduzierten Preis.",
    "wearables": "Gebrauchte Smartwatches und Fitness-Tracker. Apple Watch, Garmin & mehr mit Renewed-Zertifikat.",
    "sonstiges": "Weitere generalüberholte Elektronikartikel. Haushaltsgeräte, Roboter und mehr.",
}


# ── Öffentliche Renderer-Funktionen ──────────────────────────────────────────

def _image_attribution(img_meta: dict | None) -> str:
    """Unsplash-Pflicht-Attribution — leer wenn kein Unsplash-Bild."""
    if not img_meta or img_meta.get("source") != "unsplash":
        return ""
    return img_meta.get("attribution_html", "")


def render_page(product: dict, content: dict, seo: dict) -> str:
    """
    Rendert eine vollständige Produkt-Seite mit product.html Template.
    """
    template = _load_template("product.html")

    asin     = product.get("asin", "")
    title    = product.get("title", "Produkt")
    category = product.get("category", "Sonstiges")
    cat_slug = category.lower().replace(" ", "-").replace("ä","ae").replace("ö","oe").replace("ü","ue")

    highlights = content.get("feature_highlights", [])
    today      = date.today().strftime("%d.%m.%Y")
    year       = str(date.today().year)

    # Nav active states
    nav_active   = "text-primary font-bold border-b-2 border-primary pb-1"
    nav_inactive = "text-zinc-500 font-medium hover:text-primary"
    nav_vars = {
        "NAV_ACTIVE_LAPTOP":     nav_active if cat_slug == "laptop" else nav_inactive,
        "NAV_ACTIVE_SMARTPHONE": nav_active if cat_slug == "smartphone" else nav_inactive,
        "NAV_ACTIVE_TABLET":     nav_active if cat_slug == "tablet" else nav_inactive,
        "NAV_ACTIVE_AUDIO":      nav_active if cat_slug == "audio" else nav_inactive,
        "NAV_ACTIVE_WEARABLES":  nav_active if cat_slug == "wearables" else nav_inactive,
    }

    vars = {
        "PAGE_TITLE":          _e(seo.get("page_title", title)),
        "META_DESCRIPTION":    _e(seo.get("meta_description", "")),
        "KEYWORDS":            _e(", ".join(seo.get("keywords", []))),
        "CANONICAL_URL":       _e(seo.get("canonical_url", f"https://renewedradar.de/produkt/{product.get('slug', asin.lower())}")),
        "IMAGE_URL":           _e(product.get("image_url", "")),
        "IMAGE_ATTRIBUTION":   _image_attribution(product.get("image_meta")),
        "SCHEMA_JSON":         _schema_product(product, seo),
        "ASIN":                _e(asin),
        "PRODUCT_TITLE":       _e(title),
        "PRODUCT_TITLE_SHORT": _e(title[:50] + ("…" if len(title) > 50 else "")),
        "CATEGORY_NAME":       _e(category),
        "CATEGORY_SLUG":       _e(cat_slug),
        "CATEGORY_ICON":       CATEGORY_ICONS.get(cat_slug, "devices_other"),
        "HERO_HEADLINE":       _e(content.get("hero_headline", title)),
        "HERO_SUBLINE":        _e(content.get("hero_subline", "")),
        "AFFILIATE_URL":       _e(product.get("affiliate_url", "#")),
        "CTA_TEXT":            _e(content.get("cta_text", "Zum Amazon Angebot →")),
        "FEATURE_CHIPS_HTML":  _feature_chips(highlights),
        "FEATURE_CARDS_HTML":  _feature_cards(highlights),
        "MAIN_TEXT_HTML":      _main_text_html(content.get("main_text", "")),
        "PROS_HTML":           _pros_html(content.get("pros", [])),
        "CONS_HTML":           _cons_html(content.get("cons", [])),
        "FAQ_HTML":            _faq_html(content.get("faq", [])),
        "VERDICT":             _e(content.get("verdict", "")),
        "TODAY":               today,
        "YEAR":                year,
        **nav_vars,
    }

    return _fill(template, vars)


def render_homepage(all_products_by_category: dict, base_url: str = "https://renewedradar.de") -> str:
    """
    Rendert die RenewedRadar Homepage.
    all_products_by_category: {"Laptop": [...], "Smartphone": [...], ...}
    """
    today = date.today().strftime("%d.%m.%Y")
    year  = str(date.today().year)

    categories = [
        ("Laptop",     "laptop",     "laptop_mac",    "Laptops"),
        ("Smartphone", "smartphone", "smartphone",     "Smartphones"),
        ("Tablet",     "tablet",     "tablet_mac",     "Tablets"),
        ("Audio",      "audio",      "headphones",     "Audio"),
        ("Wearables",  "wearables",  "watch",          "Wearables"),
        ("Sonstiges",  "sonstiges",  "devices_other",  "Sonstiges"),
    ]

    # Kategorie-Kacheln
    cat_tiles = []
    for name, slug, icon, label in categories:
        count = len(all_products_by_category.get(name, []))
        cat_tiles.append(f"""
        <a href="/kategorie/{slug}" class="group bg-surface-container-lowest rounded-xl p-8 flex flex-col items-center gap-4
           transition-all duration-300 hover:shadow-[0_20px_40px_rgba(0,52,43,0.1)] hover:-translate-y-2">
          <div class="w-14 h-14 rounded-full bg-surface-container flex items-center justify-center
               text-primary transition-colors group-hover:bg-primary-fixed">
            <span class="material-symbols-outlined text-2xl">{icon}</span>
          </div>
          <span class="font-headline font-bold text-sm text-primary">{label}</span>
          <span class="text-xs text-on-surface-variant">{count} Produkte</span>
        </a>""")

    # Featured Products (2 je Kategorie)
    featured_cards = []
    for name, slug, icon, label in categories:
        prods = all_products_by_category.get(name, [])[:2]
        for p in prods:
            asin  = _e(p.get("asin", ""))
            title = _e(p.get("title", ""))
            img   = _e(p.get("image_url", ""))
            url   = _e(p.get("affiliate_url", "#"))
            pslug = p.get("slug", asin.lower())
            featured_cards.append(f"""
        <div class="group bg-surface-container-lowest rounded-xl overflow-hidden
             transition-all duration-500 hover:shadow-[0_40px_80px_rgba(0,52,43,0.12)] hover:-translate-y-2 flex flex-col">
          <div class="bg-surface-container-low overflow-hidden relative">
            <a href="/produkt/{pslug}/">
              <img alt="{title}" class="transition-transform duration-700 group-hover:scale-105"
                   src="{img}" style="width:100%; height:200px; object-fit:cover; display:block; cursor:pointer;"
                   referrerpolicy="no-referrer-when-downgrade"
                   onerror="this.style.opacity='0.2'"/>
            </a>
            <div class="absolute top-3 left-3">
              <span class="px-2.5 py-1 bg-primary-fixed text-on-primary-fixed text-[10px] font-bold uppercase tracking-wider rounded-full">{label}</span>
            </div>
          </div>
          <div class="p-5 flex flex-col flex-grow">
            <h3 class="font-headline font-bold text-primary mb-3 line-clamp-2 leading-snug text-sm">
              <a href="/produkt/{pslug}" class="hover:underline">{title}</a>
            </h3>
            <a class="mt-auto flex items-center justify-center gap-2 w-full py-3 px-4 bg-primary text-on-primary text-center rounded-lg
               font-extrabold text-sm transition-all duration-300 hover:bg-primary-container hover:scale-[1.02] shadow-md cta-glow"
               href="{url}" rel="nofollow noopener sponsored" target="_blank">
              <span class="material-symbols-outlined text-base">open_in_new</span>
              Zum Amazon Angebot →
            </a>
          </div>
        </div>""")

    t    = _theme()
    tv   = _theme_vars()
    site = t.get("site_name", "MySite")

    schema = json.dumps({
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": site,
        "url": base_url,
        "description": f"Generalüberholte Elektronik bei Amazon — geprüft, zertifiziert, günstig.",
        "potentialAction": {"@type": "SearchAction", "target": f"{base_url}/suche?q={{search_term_string}}", "query-input": "required name=search_term_string"}
    }, ensure_ascii=False)

    total = sum(len(v) for v in all_products_by_category.values())

    # Hero content (GPT-4o generated, static)
    hero_subheadline = (
        "Amazon Renewed bietet generalüberholte Produkte an, die von qualifizierten Lieferanten "
        "und einem umfassenden Prüfprozess auf Funktionalität und Aussehen geprüft wurden. "
        "Kunden erhalten eine Garantie von mindestens einem Jahr, um zusätzliche Sicherheit zu gewährleisten."
    )
    _tiles_data = [
        ("Was ist Amazon Renewed?",
         "Amazon Renewed ist eine Plattform für generalüberholte Produkte, die gründlich getestet und inspiziert wurden, "
         "um sicherzustellen, dass sie einwandfrei funktionieren und neuwertig aussehen. "
         "Diese Produkte stammen von vertrauenswürdigen Lieferanten.",
         "autorenew"),
        ("Für wen ist es geeignet?",
         "Amazon Renewed richtet sich an Kunden, die hochwertige Produkte suchen, ohne den vollen Preis für Neuware zu zahlen. "
         "Es ist ideal für Käufer, die Wert auf geprüfte Qualität und eine Garantie legen.",
         "person"),
        ("Renewed vs. Neu",
         "Renewed-Produkte bieten ähnliche Qualitätsstandards wie Neuware, da sie sorgfältig getestet und gereinigt werden. "
         "Der Hauptunterschied: Renewed-Produkte wurden bereits benutzt, sind aber voll funktionsfähig.",
         "compare"),
        ("Amazon Renewed Garantie",
         "Die Amazon Renewed Garantie deckt mindestens ein Jahr ab und bietet Kunden die Möglichkeit, "
         "das Produkt bei Funktionsmängeln zurückzugeben. "
         "Verschleißteile und rein kosmetische Mängel sind in der Regel nicht abgedeckt.",
         "verified_user"),
    ]
    hero_tiles_html = "\n".join(
        f'<div class="bg-primary-container/30 rounded-xl p-6 flex flex-col gap-3">'
        f'<div class="flex items-center gap-3 mb-1">'
        f'<span class="material-symbols-outlined text-primary-fixed text-2xl">{icon}</span>'
        f'<h3 class="font-headline font-bold text-on-primary text-sm">{title}</h3>'
        f'</div>'
        f'<p class="text-on-primary-container text-sm leading-relaxed">{text}</p>'
        f'</div>'
        for title, text, icon in _tiles_data
    )

    return f"""<!DOCTYPE html>
<html class="scroll-smooth" lang="de">
<head>
<meta charset="utf-8"/>
<meta content="width=device-width, initial-scale=1.0" name="viewport"/>
<title>{site} — Generalüberholte Elektronik bei Amazon</title>
<meta name="description" content="Generalüberholte Laptops, Smartphones, Tablets, Audio &amp; Wearables. Geprüfte Qualität zum fairen Preis. Jetzt entdecken auf {site}."/>
<link rel="canonical" href="{base_url}/"/>
<meta property="og:type" content="website"/>
<meta property="og:title" content="{site} — Generalüberholte Elektronik bei Amazon"/>
<meta property="og:description" content="Generalüberholte Laptops, Smartphones, Tablets, Audio &amp; Wearables. Geprüfte Qualität zum fairen Preis."/>
<meta property="og:url" content="{base_url}/"/>
<meta property="og:site_name" content="{site}"/>
<script type="application/ld+json">{schema}</script>
<link href="https://fonts.googleapis.com" rel="preconnect"/>
<link crossorigin="" href="https://fonts.gstatic.com" rel="preconnect"/>
<link href="{tv['FONTS_URL']}" rel="stylesheet"/>
<link href="https://fonts.googleapis.com/css2?family=Material+Symbols+Outlined:wght,FILL@100..700,0..1&display=swap" rel="stylesheet"/>
<script src="https://cdn.tailwindcss.com?plugins=forms,container-queries"></script>
<script id="tailwind-config">
  tailwind.config = {{
    darkMode: "class",
    theme: {{
      extend: {{
        colors: {tv['TAILWIND_COLORS']},
        borderRadius: {{ "DEFAULT": "0.25rem", "lg": "1rem", "xl": "1.5rem", "full": "9999px" }},
        fontFamily: {tv['TAILWIND_FONTS']}
      }}
    }}
  }}
</script>
<style>
  :root {{ --cta-glow-color: {tv['CTA_GLOW']}; }}
  .material-symbols-outlined {{ font-variation-settings: 'FILL' 0, 'wght' 400, 'GRAD' 0, 'opsz' 24; }}
  .hero-gradient {{ background: radial-gradient(circle at 50% 50%, rgba(175,239,221,0.2) 0%, rgba(248,249,250,0) 70%); }}
  .cta-glow:hover {{ box-shadow: 0 0 20px var(--cta-glow-color); }}
</style>
</head>
<body class="bg-surface font-body text-on-surface antialiased">

<!-- Nav -->
<nav class="fixed top-0 w-full z-50 bg-white/80 backdrop-blur-xl transition-all duration-300 border-b border-outline-variant/10">
<div class="max-w-7xl mx-auto px-8 flex justify-between items-center h-20">
  <div class="flex items-center gap-12">
    <a class="flex items-center gap-3 text-xl font-bold tracking-tight text-primary font-headline" href="/">
      <div class="relative w-8 h-8 flex items-center justify-center">
        <div class="absolute inset-0 border-2 border-primary/20 rounded-full"></div>
        <div class="absolute inset-1.5 border-2 border-primary/40 rounded-full animate-pulse"></div>
        <div class="w-2 h-2 bg-primary rounded-full"></div>
        <div class="absolute -top-1 -right-1 w-2 h-2 bg-primary-fixed-dim rounded-full"></div>
      </div>
      <span>{site}</span>
    </a>
    <div class="hidden md:flex items-center gap-8">
      <a class="text-zinc-500 font-medium hover:text-primary font-label text-sm tracking-wide transition-all duration-300" href="/kategorie/laptop">Laptops</a>
      <a class="text-zinc-500 font-medium hover:text-primary font-label text-sm tracking-wide transition-all duration-300" href="/kategorie/smartphone">Smartphones</a>
      <a class="text-zinc-500 font-medium hover:text-primary font-label text-sm tracking-wide transition-all duration-300" href="/kategorie/tablet">Tablets</a>
      <a class="text-zinc-500 font-medium hover:text-primary font-label text-sm tracking-wide transition-all duration-300" href="/kategorie/audio">Audio</a>
      <a class="text-zinc-500 font-medium hover:text-primary font-label text-sm tracking-wide transition-all duration-300" href="/kategorie/wearables">Wearables</a>
    </div>
  </div>
  <!-- Suchleiste -->
  <form class="relative hidden md:flex items-center" id="search-form" onsubmit="return doSearch(event)">
    <span class="material-symbols-outlined absolute left-3 text-on-surface-variant text-lg pointer-events-none">search</span>
    <input type="text" id="search-input" placeholder="Laptop, iPhone, Sony…"
           class="pl-10 pr-4 py-2 text-sm bg-surface-container-low rounded-full border border-outline-variant/30 focus:outline-none focus:border-primary/50 focus:bg-white w-48 transition-all duration-300 focus:w-72 font-label"
           autocomplete="off"/>
  </form>
</div>
</nav>
<script>
const SEARCH_INDEX = [
  {{q:["laptop","notebook","macbook","thinkpad","lenovo","dell","hp"], url:"/kategorie/laptop/"}},
  {{q:["smartphone","handy","iphone","samsung","pixel","android","galaxy"], url:"/kategorie/smartphone/"}},
  {{q:["tablet","ipad","samsung tab","surface"], url:"/kategorie/tablet/"}},
  {{q:["audio","kopfhörer","headphones","sony","bose","airpods","earbuds"], url:"/kategorie/audio/"}},
  {{q:["wearables","smartwatch","apple watch","fitbit","garmin"], url:"/kategorie/wearables/"}},
];
function doSearch(e) {{
  e.preventDefault();
  const q = document.getElementById("search-input").value.trim().toLowerCase();
  if (!q) return false;
  for (const entry of SEARCH_INDEX) {{
    if (entry.q.some(kw => q.includes(kw) || kw.includes(q))) {{
      window.location.href = entry.url;
      return false;
    }}
  }}
  window.location.href = "/#kategorien";
  return false;
}}
</script>

<main class="pt-20">

<!-- Generalüberholt Banner -->
<section class="py-4 bg-primary-fixed/40 border-b border-primary/10 px-8">
  <div class="max-w-7xl mx-auto flex flex-col sm:flex-row items-center justify-center gap-6 sm:gap-12 text-center">
    <div class="flex items-center gap-3">
      <span class="material-symbols-outlined text-primary text-xl">verified</span>
      <span class="text-sm text-on-surface font-medium">
        <strong>Generalüberholt</strong> = professionell aufbereitet, geprüft und wie neu — mit Garantie.
      </span>
    </div>
    <div class="hidden sm:block w-px h-5 bg-primary/20"></div>
    <div class="flex items-center gap-2">
      <span class="material-symbols-outlined text-primary text-xl">savings</span>
      <span class="text-sm text-on-surface-variant">Bis zu <strong class="text-primary">40% günstiger</strong> als Neuware</span>
    </div>
    <div class="hidden sm:block w-px h-5 bg-primary/20"></div>
    <div class="flex items-center gap-2">
      <span class="material-symbols-outlined text-primary text-xl">recycling</span>
      <span class="text-sm text-on-surface-variant"><strong class="text-primary">Nachhaltig</strong> kaufen — CO₂ einsparen</span>
    </div>
  </div>
</section>

<!-- Hero -->
<section class="relative overflow-hidden hero-gradient pt-24 pb-32 px-8">
  <div class="max-w-7xl mx-auto text-center relative z-10">
    <div class="inline-flex items-center gap-2 px-4 py-2 bg-primary-fixed/40 text-on-primary-fixed rounded-full text-xs font-bold uppercase tracking-widest mb-8">
      <span class="material-symbols-outlined text-sm">verified</span>
      Amazon Renewed Zertifiziert
    </div>
    <h1 class="font-headline font-extrabold text-5xl md:text-6xl leading-tight tracking-tight text-primary max-w-4xl mx-auto mb-6">
      Premium-Technik.<br/>Generalüberholt. Geprüft.
    </h1>
    <p class="text-lg text-on-surface-variant max-w-2xl mx-auto mb-12 leading-relaxed">
      {hero_subheadline}
    </p>
    <div class="flex flex-col sm:flex-row items-center justify-center gap-4">
      <a class="inline-flex items-center gap-3 px-12 py-5 bg-primary text-on-primary rounded-lg font-extrabold text-lg hover:bg-primary-container transition-all duration-300 shadow-xl cta-glow hover:scale-[1.03]" href="#kategorien">
        <span class="material-symbols-outlined">shopping_bag</span>
        Jetzt Angebote ansehen →
      </a>
    </div>
  </div>
  <div class="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[800px] h-[800px] opacity-15 pointer-events-none">
    <div class="w-full h-full bg-primary-fixed rounded-full blur-[120px]"></div>
  </div>
</section>

<!-- Info Tiles -->
<section class="py-16 px-8 bg-primary">
  <div class="max-w-7xl mx-auto">
    <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-6">
      {hero_tiles_html}
    </div>
  </div>
</section>

<!-- Kategorien -->
<section class="py-20 px-8 bg-surface-container-low" id="kategorien">
  <div class="max-w-7xl mx-auto">
    <div class="text-center mb-12">
      <h2 class="font-headline text-3xl font-extrabold text-primary mb-3">Alle Kategorien</h2>
      <p class="text-on-surface-variant">Wähle eine Kategorie und entdecke generalüberholte Produkte.</p>
    </div>
    <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-4">
      {"".join(cat_tiles)}
    </div>
  </div>
</section>

<!-- Featured Products -->
<section class="py-20 px-8 bg-surface">
  <div class="max-w-7xl mx-auto">
    <div class="flex items-end justify-between mb-10">
      <div>
        <h2 class="font-headline text-3xl font-extrabold text-primary mb-2">Ausgewählte Angebote</h2>
        <p class="text-on-surface-variant">Top-Produkte aus jeder Kategorie</p>
      </div>
      <a class="text-primary font-semibold text-sm hover:underline hidden md:block" href="/sites/renewed-radar/">Alle anzeigen →</a>
    </div>
    <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-6">
      {"".join(featured_cards)}
    </div>
  </div>
</section>

<!-- Trust Strip -->
<section class="py-16 px-8 bg-surface-container-low">
  <div class="max-w-7xl mx-auto">
    <div class="grid grid-cols-1 md:grid-cols-3 gap-8 text-center">
      <div class="flex flex-col items-center gap-4">
        <div class="w-14 h-14 rounded-full bg-primary-fixed flex items-center justify-center">
          <span class="material-symbols-outlined text-primary text-2xl">verified_user</span>
        </div>
        <h3 class="font-headline font-bold text-primary">Geprüfte Qualität</h3>
        <p class="text-on-surface-variant text-sm leading-relaxed">Jedes Gerät wird professionell getestet und auf Werkseinstellungen zurückgesetzt.</p>
      </div>
      <div class="flex flex-col items-center gap-4">
        <div class="w-14 h-14 rounded-full bg-primary-fixed flex items-center justify-center">
          <span class="material-symbols-outlined text-primary text-2xl">account_balance_wallet</span>
        </div>
        <h3 class="font-headline font-bold text-primary">Bis zu 40% günstiger</h3>
        <p class="text-on-surface-variant text-sm leading-relaxed">Premium-Technik zu fairen Preisen. Ohne Abstriche bei der Leistung.</p>
      </div>
      <div class="flex flex-col items-center gap-4">
        <div class="w-14 h-14 rounded-full bg-primary-fixed flex items-center justify-center">
          <span class="material-symbols-outlined text-primary text-2xl">eco</span>
        </div>
        <h3 class="font-headline font-bold text-primary">Nachhaltiger Kauf</h3>
        <p class="text-on-surface-variant text-sm leading-relaxed">Weniger Elektronikschrott. Generalüberholt ist das Richtige für Umwelt und Geldbeutel.</p>
      </div>
    </div>
  </div>
</section>

</main>

<!-- Footer -->
<footer class="bg-zinc-900 text-zinc-50">
  <div class="max-w-7xl mx-auto py-16 px-8">
    <div class="flex flex-col md:flex-row justify-between items-start gap-10 mb-10 border-b border-zinc-800 pb-10">
      <div class="flex flex-col gap-4 max-w-sm">
        <a class="flex items-center gap-2 text-lg font-black text-white font-headline" href="/">
          <div class="w-6 h-6 flex items-center justify-center border border-white/20 rounded-full relative">
            <div class="w-1.5 h-1.5 bg-white rounded-full"></div>
            <div class="absolute inset-0.5 border border-white/40 rounded-full"></div>
          </div>
          <span>{site}</span>
        </a>
        <p class="text-zinc-400 text-sm leading-relaxed">
          * Als Amazon-Partner verdiene ich an qualifizierten Verkäufen. Preise können sich ändern.
          Letzte Aktualisierung: {today}. Alle Angaben ohne Gewähr.
        </p>
      </div>
      <div class="flex flex-wrap gap-8">
        <a class="text-zinc-400 hover:text-teal-300 text-sm transition-colors" href="/impressum">Impressum</a>
        <a class="text-zinc-400 hover:text-teal-300 text-sm transition-colors" href="/datenschutz">Datenschutz</a>
        <a class="text-zinc-400 hover:text-teal-300 text-sm transition-colors" href="/affiliate-hinweis">Affiliate-Hinweis</a>
        <a class="text-zinc-400 hover:text-teal-300 text-sm transition-colors" href="/kontakt">Kontakt</a>
      </div>
    </div>
    <p class="text-zinc-500 text-sm">&copy; {year} {site} &middot; {t.get('site_domain','')} &middot; {t.get('tagline','')}</p>
  </div>
</footer>

</body>
</html>"""


def render_category_page(category: str, products: list, base_url: str = "https://renewedradar.de") -> str:
    """
    Rendert eine Kategorie-Übersichtsseite mit category.html Template.
    products: Liste von product-dicts (angereichert mit slug, affiliate_url, image_url)
    """
    template   = _load_template("category.html")
    cat_slug   = category.lower().replace(" ", "-").replace("ä","ae").replace("ö","oe").replace("ü","ue")
    icon       = CATEGORY_ICONS.get(cat_slug, "devices_other")
    desc       = CATEGORY_DESCRIPTIONS.get(cat_slug, f"Generalüberholte {category} bei Amazon.")
    canon_url  = f"{base_url}/kategorie/{cat_slug}"
    site_name  = _theme().get("site_name", "")
    page_title = f"Generalüberholte {category} kaufen — Test & Vergleich | {site_name}"
    meta_desc  = f"Die besten generalüberholten {category} auf Amazon. Geprüfte Qualität, faire Preise. Jetzt vergleichen auf {site_name}."
    today      = date.today().strftime("%d.%m.%Y")
    year       = str(date.today().year)

    # Nav active states
    nav_active   = "text-primary font-bold border-b-2 border-primary pb-1"
    nav_inactive = "text-zinc-500 font-medium hover:text-primary"

    vars = {
        "PAGE_TITLE":           _e(page_title),
        "META_DESCRIPTION":     _e(meta_desc),
        "CANONICAL_URL":        _e(canon_url),
        "SCHEMA_JSON":          _schema_category(category, canon_url, desc),
        "CATEGORY_NAME":        _e(category),
        "CATEGORY_SLUG":        _e(cat_slug),
        "CATEGORY_ICON":        icon,
        "CATEGORY_DESCRIPTION": _e(desc),
        "CATEGORY_TEXT_HTML":   _main_text_html(
            f"## Warum {category} generalüberholt kaufen?\n\n"
            f"Generalüberholte {category} bieten dieselbe Leistung wie Neugeräte — "
            f"zu einem deutlich günstigeren Preis. Jedes Gerät wird professionell geprüft, "
            f"gereinigt und auf Werkseinstellungen zurückgesetzt.\n\n"
            f"### Amazon Renewed Garantie\n\n"
            f"Alle hier gelisteten Produkte sind Teil des Amazon Renewed Programms. "
            f"Das bedeutet: 12 Monate Garantie, kostenlose Rückgabe innerhalb von 30 Tagen "
            f"und professionell geprüfte Qualität.\n\n"
            f"### Für wen lohnt es sich?\n\n"
            f"Wer nicht das neueste Modell benötigt, aber auf zuverlässige Technik setzt, "
            f"trifft mit generalüberholten {category} eine kluge Entscheidung — "
            f"für den Geldbeutel und für die Umwelt."
        ),
        "PRODUCT_COUNT":        str(len(products)),
        "PRODUCT_CARDS_HTML":   "\n".join(_product_card_html(p) for p in products),
        "NAV_ACTIVE_LAPTOP":     nav_active if cat_slug == "laptop" else nav_inactive,
        "NAV_ACTIVE_SMARTPHONE": nav_active if cat_slug == "smartphone" else nav_inactive,
        "NAV_ACTIVE_TABLET":     nav_active if cat_slug == "tablet" else nav_inactive,
        "NAV_ACTIVE_AUDIO":      nav_active if cat_slug == "audio" else nav_inactive,
        "NAV_ACTIVE_WEARABLES":  nav_active if cat_slug == "wearables" else nav_inactive,
        "TODAY":                today,
        "YEAR":                 year,
    }

    return _fill(template, vars)
