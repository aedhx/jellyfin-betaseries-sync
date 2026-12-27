# Changelog

## 1.0.0 — 2026-12-27
- First public release.
- Episodes (TVDB id, fallback series + S/E through Jellyfin API) and movies (TMDB / IMDb id).
- Multi-user OAuth linking (`/auth?user=`), shared default account, un-watch sync.
- Status page, health and log endpoints, de-duplication, retries on BetaSeries 5xx.
- Docker image (amd64, arm64, armv7) built by GitHub Actions.
