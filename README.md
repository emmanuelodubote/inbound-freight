# Inbound Freight Cost Analysis

Tableau packaged workbook comparing inbound vendor lanes and partial versus full truckload costs for a fictional grocery distributor (2024): lane map, LTL vs FTL breakeven, consolidation candidates, vendor rate creep and accessorial outliers. A Python model computes every figure. Synthetic shipments on real US city locations.

Part of Emmanuel Odubote's finance portfolio.

## Run

```bash
uv run python build.py            # generates data, writes the .twbx
uv run pytest
```

The .twbx is validated structurally; open it in Tableau Desktop to confirm.
