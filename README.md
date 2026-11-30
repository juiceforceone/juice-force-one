# Juice Force One

Private-jet empty legs from [flyxo.com/flight-deals](https://flyxo.com/flight-deals/) and
[chartright.com/empty-legs](https://www.chartright.com/empty-legs/), filtered to
flights departing or arriving in Toronto and flights departing European cities. Toronto and Amsterdam
flights are highlighted.

Prices can be shown in CAD, USD or EUR. A GitHub Actions job (`.github/workflows/update.yml`) re-checks both sites every 3 hours and publishes
the page in `docs/` with GitHub Pages. To refresh right away: **Actions → Update deals → Run workflow**.
