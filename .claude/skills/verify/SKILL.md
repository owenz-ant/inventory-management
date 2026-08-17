---
name: verify
description: Build, launch and drive this app (FastAPI :8001 + Vue/Vite :3000) to observe a change end-to-end. Use before committing product changes.
---

# Verify — Factory Inventory Management System

## Launch

```bash
# Backend (no auto-reload: restart after editing server/*.py or server/data/*.json)
cd server && uv sync && (uv run python main.py > /tmp/inventory-backend.log 2>&1 &)
# Frontend (Vite HMR picks up client changes automatically)
cd client && npm install && (npm run dev > /tmp/inventory-frontend.log 2>&1 &)
# Health
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8001/docs      # 200
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:3000/          # 200
```

`scripts/start.sh` / `scripts/stop.sh` do the same. If `curl localhost` returns `000`,
you are inside the tool sandbox — rerun the command with the sandbox disabled.

## Drive the API (surface: HTTP)

```bash
curl -s 'localhost:8001/api/inventory?warehouse=Tokyo' | python3 -m json.tool | head
curl -s 'localhost:8001/api/restock/recommendations?budget=25000'
curl -s -X POST localhost:8001/api/restock-orders -H 'content-type: application/json' \
  -d '{"budget":5000,"warehouse":"London","items":[{"sku":"FLT-405","name":"Oil Filter Cartridge","quantity":100,"unit_price":8.25}]}'
```

Probe with wrong method (405), malformed JSON / missing fields (422), `budget=-1` (422).

## Drive the UI (surface: browser)

Preferred: `mcp__playwright__*` tools when the playwright MCP server is loaded
(`.mcp.json` / `claude mcp add playwright npx @playwright/mcp@latest`).

Fallback (headless Chromium via Python Playwright):

```bash
PLAYWRIGHT_BROWSERS_PATH=~/code/ms-playwright python3 -m playwright install chromium
# needs libasound2 (apt: libasound2t64) on a bare box
```

```python
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch(headless=True, args=['--no-sandbox'])
    pg = b.new_page(viewport={'width': 1280, 'height': 900})
    pg.goto('http://localhost:3000/restocking'); pg.wait_for_selector('.restock-table tbody tr')
    pg.select_option('.filters-container select >> nth=1', 'Tokyo')   # global Location filter
    pg.click('.order-button'); pg.wait_for_selector('.success-banner')
    pg.screenshot(path='shot.png')
```

Useful selectors: `.nav-tabs a`, `.filters-container select` (0 period, 1 location,
2 category, 3 status), `.stat-value`, `.card-title`, `table tbody tr`, `.badge`.
Switch locale with `localStorage.setItem('app-locale','ja')` then reload.

## Gotchas

- Backend data is in-memory; POSTed restock orders vanish on restart.
- `App.vue` calls `/api/tasks` on every load and logs a 404 — pre-existing noise.
- `Dashboard.vue` references a missing `PurchaseOrderModal` component — pre-existing warning.
- Full-page screenshots show the sticky header mid-page; clip to viewport instead.
