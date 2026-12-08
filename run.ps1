# Run whenever you like (any time, any number of times a day):
#   .\run.ps1               new ads + up to 600 detail pages, plus 230 sweep pages on the first run of each day
#                           (the sweep re-reads all listing pages about once a week; its first pass is the backfill)
#   .\run.ps1 -DetailsOnly  catch-up: open every queued ad page (specs, images, description, seller claims), nothing else.
#                           Takes about 1 hour per 600 ads; Stop (or Ctrl+C) any time, the rest stays queued.
# Before scraping, it copies the database to data\vehicles.backup.db (one previous copy is kept).
param([switch]$DetailsOnly)
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$py = "$root\.venv\Scripts\python.exe"
$dbFile = "$root\data\vehicles.db"
$marker = "$root\data\last_sweep.txt"
$today = [DateTime]::UtcNow.AddHours(5.5).ToString("yyyy-MM-dd")  # Sri Lanka date

if (Test-Path $dbFile) { Copy-Item $dbFile "$root\data\vehicles.backup.db" -Force }

$sweep = 0
if ($DetailsOnly) {
    Write-Host "Scraping: details only, the whole queue  (log: data\scrape.log)"
    & $py "$root\scraper.py" --details 1000000 --log "$root\data\scrape.log"
} else {
    $sweep = 230  # ~1,600 listing pages in the 5 categories / 7 days
    if ((Test-Path $marker) -and ((Get-Content $marker -Raw).Trim() -eq $today)) { $sweep = 0 }
    Write-Host "Scraping: new ads, details, sweep pages = $sweep  (log: data\scrape.log)"
    & $py "$root\scraper.py" --fresh --details 600 --sweep $sweep --log "$root\data\scrape.log"
}
$code = $LASTEXITCODE

if ($code -eq 0) {
    if ($sweep -gt 0) { Set-Content $marker $today -Encoding ascii }
    Write-Host "Done."
} elseif ($code -eq 2) {
    Write-Host "Stopped early: the site refused or served an unexpected page. Progress is saved; try again later."
} else {
    Write-Host "Failed with exit code $code. See data\scrape.log."
}
exit $code
