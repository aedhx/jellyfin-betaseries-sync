# Changelog

## 1.2.1 — 2026-12-27
- `import_watched` no longer echoes the items it marks in Jellyfin back to BetaSeries.

## 1.2.0 — 2026-12-27
- Scheduled tasks (`sync.py`): `import_watched` (BetaSeries history -> Jellyfin played flags), `next_up_playlist` (Jellyfin playlist of next unseen episodes), `follows_to_seerr`, `wishlist_to_seerr`, `archive_to_sonarr`, `weekly_digest` (Telegram).
- Jellyfin user ratings -> BetaSeries notes (`SYNC_RATINGS`).
- `/tasks` status endpoint and `POST /tasks/run?task=<name>` manual trigger.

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
