# Downloads the latest database from the GitHub release into data\vehicles.db (replaces the local copy).
New-Item -ItemType Directory -Force "$PSScriptRoot\data" | Out-Null
Invoke-WebRequest "https://github.com/ErandaWijewantha/lk-vehicle-market/releases/download/data/vehicles.db" `
    -OutFile "$PSScriptRoot\data\vehicles.db"
Write-Host "Saved to $PSScriptRoot\data\vehicles.db"
