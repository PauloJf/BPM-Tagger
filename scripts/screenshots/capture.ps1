<#
.SYNOPSIS
    Regenerate docs/screenshots from a made-up demo library (needs Docker).

.EXAMPLE
    pwsh scripts/screenshots/capture.ps1
    pwsh scripts/screenshots/capture.ps1 run home-mobile   # only these
#>
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
if (-not (Test-Path (Join-Path $repo 'frontend/dist/index.html'))) {
    throw 'Build the UI first: npm --prefix frontend ci; npm --prefix frontend run build'
}
docker build -t bpm-tagger-shots -f (Join-Path $PSScriptRoot 'Dockerfile') $repo
if ($LASTEXITCODE) { exit $LASTEXITCODE }
# The app is mounted read-only; only the images come out.
docker run --rm -v "${repo}:/app:ro" -v "${repo}/docs/screenshots:/out" -e SHOT_OUT=/out -e PYTHONDONTWRITEBYTECODE=1 `
    -w /app bpm-tagger-shots python scripts/screenshots/capture.py @args
exit $LASTEXITCODE
