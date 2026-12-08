# Run whenever you like (any time, any number of times a day):
#   new ads + up to 600 detail pages every run, plus 40 backfill pages on the first run of each day.
# Before scraping, it copies the database to data\vehicles.backup.db (one previous copy is kept).
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$py = "$root\.venv\Scripts\python.exe"
$dbFile = "$root\data\vehicles.db"
$marker = "$root\data\last_backfill.txt"
$today = [DateTime]::UtcNow.AddHours(5.5).ToString("yyyy-MM-dd")  # Sri Lanka date

if (Test-Path $dbFile) { Copy-Item $dbFile "$root\data\vehicles.backup.db" -Force }

$backfill = 40
if ((Test-Path $marker) -and ((Get-Content $marker -Raw).Trim() -eq $today)) { $backfill = 0 }
Write-Host "Scraping: new ads, details, backfill pages = $backfill  (log: data\scrape.log)"

& $py "$root\scraper.py" --fresh --details 600 --backfill $backfill --log "$root\data\scrape.log"
$code = $LASTEXITCODE

if ($code -eq 0) {
    if ($backfill -gt 0) { Set-Content $marker $today -Encoding ascii }
    Write-Host "Done."
} elseif ($code -eq 2) {
    Write-Host "Stopped early: the site refused or served an unexpected page. Progress is saved; try again later."
} else {
    Write-Host "Failed with exit code $code. See data\scrape.log."
}
exit $code
