# Changelog

## 1.1.0 — 2026-12-27
- `ItemAdded` events flag the episode as *downloaded* on BetaSeries (`MARK_DOWNLOADED`), using the `DOWNLOAD_ACCOUNT` account.
- Shows not followed yet are added to the account automatically (`AUTO_FOLLOW`).
- Shared episode lookup for watched and downloaded paths.

## 1.0.0 — 2026-12-27
- First public release.
- Episodes (TVDB id, fallback series + S/E through Jellyfin API) and movies (TMDB / IMDb id).
- Multi-user OAuth linking (`/auth?user=`), shared default account, un-watch sync.
- Status page, health and log endpoints, de-duplication, retries on BetaSeries 5xx.
- Docker image (amd64, arm64, armv7) built by GitHub Actions.
