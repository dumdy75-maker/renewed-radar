# renewedradar.de — Affiliate Site

## Status: 35 Seiten live ✅ · 7 Kategorien
Letzter Audit: 23.04.2026 (ASIN-Audit, 42 → 35 Produkte, 7 Rotationen per 410 entfernt)

## URLs
- Live: https://renewedradar.de
- Dashboard: http://localhost:8877/dashboard
- Affiliate: `renewedradar-21` (Amazon Partnernet: `annifunny-21`)

## Tech Stack
Python · Ollama qwen2.5:14b · OpenAI GPT-4o · Imagen 4 Fast · Ionos SFTP
Pipeline: `modules/renewed_radar/pipeline.py`

## Dateien
```
modules/renewed_radar/
├── config.json          → Einstellungen
├── theme.json           → Design (#00342b)
├── products.json        → 35 ASINs (Source of Truth!)
├── pipeline.py          → Hauptpipeline + Auto-Render
├── model_selector.py    → Ollama/OpenAI Routing
├── product_agent.py     → Produktdaten
├── seo_agent.py         → Keywords · Slug · Meta
├── content_generator.py → GPT-4o Texte
├── quality_agent.py     → Scoring 1-10
├── rewrite_agent.py     → Text-Optimierung
├── image_resolver.py    → Imagen 4 · FLUX · Unsplash
├── renderer.py          → HTML aus Templates
└── templates/
    ├── homepage.html
    ├── product.html     → (ohne ASIN-Badge seit 23.04.2026)
    └── category.html
```

## Kategorien (Stand 23.04.2026)
Laptop · Smartphone · Tablet · Audio · Wearables · Smart Home · Sonstiges

## Neue ASIN hinzufügen

**Via Dashboard:** http://localhost:8877/dashboard → Sidebar „Neue ASIN"

**Via Scheduler API:**
```bash
curl -X POST http://localhost:8877/api/scheduler/add \
  -H 'Content-Type: application/json' \
  -d '{"type":"generate_asin","data":{"asin":"ASIN_HIER","affiliate_tag":"renewedradar-21","canonical_base":"https://renewedradar.de"}}'
curl -X POST http://localhost:8877/api/scheduler/run-now
```

**Direkt via Python:**
```bash
.venv/bin/python3 -c "
import asyncio, sys; sys.path.insert(0,'.')
from core.overnight_runner import get_runner
asyncio.run(get_runner().process_chunk())
"
```

**SFTP Deploy einzelner Seite:**
```bash
.venv/bin/python3 -c "
import sys; sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from core.deploy.sftp_deploy import deploy
deploy(slug='SLUG-HIER')
"
```

## Kritische Eigenheiten
- **SFTP Root:** `/renewedradar/` (OHNE `.de` Suffix!)
- **Amazon Widget:** kaputt (CNAME dead) — nie verwenden.
- **Quality-Gate:** ≥7.5 deploy · 6–7.4 → 1× rewrite · <6 → 2× rewrite.
- **Template:** ASIN-Overlay-Badge entfernt (Block 3 Fix 23.04.2026).
- **products.json Source of Truth:** NUR `modules/renewed_radar/products.json` — NIE `data/`.

## API Routes
```
POST /api/modules/renewed-radar/run      → neue ASIN generieren
POST /api/renewed-radar/generate-site    → alles neu generieren
GET  /produkt/{slug}/                    → Produktseite
GET  /kategorie/{name}/                  → Kategorieseite
GET  /                                    → Homepage
```

## .htaccess Redirects (Stand 23.04.2026)
- 3× 301/410 Ghost-Cleanup (iPhone 13/15 legacy)
- 7× 410 ASIN-Rotationen (Roborock S5 · Marshall Stanmore II · Sennheiser HD 660 S · JBL Charge 4 · Sony WH-1000XM3 · Echo Show 5 Gen3 · Echo Dot Gen3)
- 2× 301 smart_home-Slug-Legacy

## Rollback
- `asin-audit-20260423-pre` → vor 23.04.2026 Audit
- Audit-Report: `data/reports/asin_audit_final_2026-04-23.md`

## Offene Punkte
- [ ] Google Analytics einbauen
- [ ] Google Search Console — Sitemap einreichen
- [ ] PA-API sobald 3 Sales erreicht
- [ ] Produkt-Monitoring täglich 06:00 Uhr

## Knowledge Base
```bash
curl "http://localhost:8877/api/knowledge/session/renewed_radar"
```
