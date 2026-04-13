# renewedradar.de — Affiliate Site

## Status: 38 Seiten live ✅ | 6 Kategorien

## URLs
- Live:      https://renewedradar.de
- Dashboard: http://192.168.178.56:8877/dashboard
- Affiliate: renewedradar-21 (Amazon Partnernet: annifunny-21)

## Neue ASIN hinzufügen
```bash
curl -X POST http://localhost:8877/api/scheduler/add \
  -H 'Content-Type: application/json' \
  -d '{"type":"generate_asin","data":{"asin":"ASIN_HIER","affiliate_tag":"renewedradar-21","canonical_base":"https://renewedradar.de"}}'

curl -X POST http://localhost:8877/api/scheduler/run-now
```

## Tech Stack
Python · Ollama qwen2.5:14b · Unsplash API · Ionos SFTP
Pipeline: modules/renewed_radar/pipeline.py

## Kritische Eigenheiten (Details in Knowledge Base)
- SFTP Root: `/renewedradar/` (OHNE .de Suffix!)
- Amazon Widget: KAPUTT — nie verwenden → Unsplash stattdessen
- Quality: Score ≥7.5 deploy · 6–7.4 → 1× rewrite · <6 → 2× rewrite

## Offene Punkte
- [ ] Google Analytics einbauen
- [ ] Google Search Console — Sitemap einreichen
- [ ] PA-API sobald 3 Sales erreicht
- [ ] Produkt-Monitoring täglich 06:00

## Knowledge Base
```bash
# Vollständiger Kontext für neue Session:
curl "http://localhost:8877/api/knowledge/session/renewed_radar"
```
