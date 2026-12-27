# jellyfin-betaseries-sync

Marks episodes and movies as **watched on [BetaSeries](https://www.betaseries.com)** when you watch them in **Jellyfin**, on any client (TV apps, phones, web, Moonfin, Infuse...). Also un-marks them if you un-tick "watched" in Jellyfin.

*Version française plus bas.*

- One tiny container (Python standard library only, ~30 MB image, runs on x86 and Raspberry Pi).
- Uses the official **Jellyfin Webhook plugin** as the source of events: no Jellyfin plugin to write, nothing injected in the server.
- **Multi-user**: each Jellyfin user links their own BetaSeries account through OAuth (or share one "default" account).
- Episodes are matched by their **TVDB id**, with a fallback on series TVDB id + season/episode number through the Jellyfin API. Movies are matched by **TMDB** or **IMDb** id.
- **Downloaded flag**: when Sonarr/Radarr drop a new episode in Jellyfin (requested through Seerr or not), the episode is flagged *downloaded* on BetaSeries and the show is added to your account if it is not followed yet.
- **Both directions**: optional scheduled tasks import your BetaSeries history into Jellyfin, keep a "next up" playlist, send new follows and movies to see to Seerr, unmonitor archived shows in Sonarr, sync ratings, and post a weekly digest on Telegram.
- Web page with status, linked accounts and recent activity.

## How it works

```
Jellyfin ──(Webhook plugin: PlaybackStop / UserDataSaved)──▶ jellyfin-betaseries-sync ──▶ api.betaseries.com
```

Jellyfin fires `PlaybackStop` with `PlayedToCompletion=true` once a video reaches its "played" threshold (Jellyfin setting *Max resume percentage*, 90 % by default), and `UserDataSaved` when the watched flag is toggled by hand. The service turns those into `POST /episodes/watched` or `POST /movies/movie` calls on BetaSeries.

## Setup (5 minutes)

### 1. Create a BetaSeries API key

Log in on BetaSeries, open <https://www.betaseries.com/api/> and create a key. Set the application's **redirect URL** to:

```
http://<ip-of-this-service>:5090/auth/callback
```

You get a *client id* (12 characters) and a *client secret*.

### 2. Run the service

```bash
mkdir jellyfin-betaseries-sync && cd jellyfin-betaseries-sync
curl -O https://raw.githubusercontent.com/CHANGEME/jellyfin-betaseries-sync/main/docker-compose.yml
curl -o .env https://raw.githubusercontent.com/CHANGEME/jellyfin-betaseries-sync/main/.env.example
# edit .env: BS_CLIENT_ID, BS_CLIENT_SECRET, PUBLIC_URL (and optionally JF_URL / JF_API_KEY)
docker compose up -d
```

Open `http://<ip>:5090/` to check the status page.

### 3. Link your BetaSeries account

- One account for everyone: open `http://<ip>:5090/auth`
- One account per Jellyfin user: open `http://<ip>:5090/auth?user=<jellyfin username>` for each user

BetaSeries asks you to authorize the application, then the service stores the token in `data/tokens/`.

### 4. Point the Jellyfin Webhook plugin at the service

Dashboard → Plugins → Catalog → install **Webhook** (Jellyfin Stable repository), restart Jellyfin, then Dashboard → Plugins → Webhook → **Add Generic Destination**:

| Field | Value |
|---|---|
| Webhook Name | BetaSeries sync |
| Webhook Url | `http://<ip>:5090/webhook` |
| Notification Type | **Playback Stop**, **User Data Saved** and **Item Added** |
| Item Type | **Movies** and **Episodes** |
| Send All Properties | **checked** |
| Request Header | `Content-Type: application/json` |

Save. Watch an episode: it shows up in `http://<ip>:5090/log` and on BetaSeries within seconds.

## Scheduled synchronisations (optional)

Besides the real-time webhook, the service runs background tasks every `SYNC_INTERVAL_MINUTES` (60 by default). Each one can be switched on or off. Status: `/tasks`; run one by hand: `curl -X POST http://<ip>:5090/tasks/run?task=import_watched`.

| Task | Direction | What it does | Needs |
|---|---|---|---|
| `import_watched` (on) | BetaSeries → Jellyfin | marks as played in Jellyfin the episodes and movies already seen on BetaSeries (watched elsewhere: Netflix, friends...). Never un-marks. | `JF_URL`, `JF_API_KEY`, `DEFAULT_JELLYFIN_USER` |
| `next_up_playlist` (on) | BetaSeries → Jellyfin | keeps a playlist with the next unseen episode of every followed show that is in your library | same |
| ratings (on) | Jellyfin → BetaSeries | a user rating in Jellyfin becomes a 1–5 note on BetaSeries | — |
| `follows_to_seerr` (off) | BetaSeries → Seerr | a show newly followed on BetaSeries is requested in Seerr (first run only records the current list) | `SEERR_URL`, `SEERR_API_KEY` |
| `wishlist_to_seerr` (off) | BetaSeries → Seerr | a movie added to "to see" on BetaSeries is requested in Seerr | same |
| `archive_to_sonarr` (off) | BetaSeries → Sonarr | a show archived on BetaSeries is unmonitored in Sonarr | `SONARR_URL`, `SONARR_API_KEY` |
| `weekly_digest` (off) | BetaSeries → Telegram | once a week, new shows on BetaSeries that are not in Sonarr | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` |

## Configuration

| Variable | Required | Description |
|---|---|---|
| `BS_CLIENT_ID` | yes | BetaSeries API key |
| `BS_CLIENT_SECRET` | yes | BetaSeries OAuth secret |
| `PUBLIC_URL` | yes | URL of this service as seen from your browser, e.g. `http://192.168.1.10:5090` |
| `BS_REDIRECT_URI` | no | Overrides `PUBLIC_URL/auth/callback` if you use a reverse proxy |
| `JF_URL`, `JF_API_KEY` | recommended | Lets the service resolve an episode through the series when the file has no TVDB episode id |
| `JF_USERS` | no | Comma-separated Jellyfin usernames to sync. Empty = everyone |
| `FALLBACK_TO_DEFAULT` | no | Use the `default` account for users without their own link (default `true`) |
| `SYNC_UNWATCH` | no | Also un-mark on BetaSeries when un-ticked in Jellyfin (default `true`) |
| `MARK_DOWNLOADED` | no | Flag episodes as *downloaded* on BetaSeries when they are added to Jellyfin (default `true`) |
| `AUTO_FOLLOW` | no | Add the show to the BetaSeries account when a downloaded episode belongs to a show you do not follow yet (default `true`) |
| `DOWNLOAD_ACCOUNT` | no | Which linked account receives the *downloaded* flags (default `default`) |
| `PORT` | no | Listening port (default `5090`) |

Endpoints: `/` status page, `/health` JSON, `/log` last events, `/tasks` scheduler status, `POST /tasks/run?task=` manual run, `/auth[?user=]` link an account, `POST /webhook` Jellyfin destination.

## Notes and limits

- Matching relies on the TVDB / TMDB ids Jellyfin stores for your items. Series scraped with TheTVDB or TMDB providers work out of the box.
- Duplicate events within 10 minutes for the same item and user are ignored. BetaSeries itself ignores a second "watched" on an already watched episode.
- Tokens are stored as plain files under `data/tokens/` with mode 600. Keep the `data` folder private.
- Not affiliated with BetaSeries or Jellyfin.

## Development

```bash
python -m unittest discover -s tests -v
docker build -t jellyfin-betaseries-sync .
```

Pull requests welcome. Licensed under MIT.

---

# Version française

Marque automatiquement comme **vus sur BetaSeries** les épisodes et films que tu regardes dans **Jellyfin**, quel que soit le client (apps TV, téléphone, web, Moonfin, Infuse...). Décocher "vu" dans Jellyfin retire aussi le vu sur BetaSeries.

- Un seul petit conteneur (Python standard, image d'environ 30 Mo, fonctionne sur x86 et Raspberry Pi).
- S'appuie sur le **plugin Webhook officiel de Jellyfin** : rien à installer de plus côté serveur.
- **Multi-utilisateurs** : chaque utilisateur Jellyfin relie son propre compte BetaSeries (ou un compte "par défaut" partagé).
- Épisodes retrouvés par leur **identifiant TVDB**, avec repli sur la série + numéro d'épisode via l'API Jellyfin. Films par **TMDB** ou **IMDb**.
- **Dans les deux sens** : tâches planifiées optionnelles pour importer ton historique BetaSeries dans Jellyfin, maintenir une playlist "À voir", envoyer tes nouveaux suivis et films à voir vers Seerr, passer en non surveillé dans Sonarr les séries archivées, synchroniser les notes, et recevoir un digest hebdo sur Telegram (voir la section anglaise *Scheduled synchronisations*).
- **Statut "récupéré"** : quand Sonarr dépose un nouvel épisode dans Jellyfin (demandé via Seerr ou non), l'épisode est marqué récupéré sur BetaSeries et la série ajoutée à ton compte si tu ne la suis pas encore.

## Installation

1. **Clé API BetaSeries** : connecté à ton compte, ouvre <https://www.betaseries.com/api/>, crée une clé, et indique comme URL de redirection `http://<ip-du-service>:5090/auth/callback`. Tu obtiens une clé (client id) et un secret.
2. **Lance le service** : récupère `docker-compose.yml` et `.env.example` (à renommer `.env`), renseigne `BS_CLIENT_ID`, `BS_CLIENT_SECRET`, `PUBLIC_URL` (et de préférence `JF_URL` / `JF_API_KEY`), puis `docker compose up -d`. La page `http://<ip>:5090/` affiche l'état.
3. **Relie ton compte** : `http://<ip>:5090/auth` pour un compte commun, ou `http://<ip>:5090/auth?user=<utilisateur jellyfin>` pour un compte par utilisateur. BetaSeries demande l'autorisation, le jeton est mémorisé.
4. **Plugin Webhook de Jellyfin** : Tableau de bord → Extensions → Catalogue → **Webhook** (dépôt Jellyfin Stable), redémarre Jellyfin, puis ajoute une **destination générique** : URL `http://<ip>:5090/webhook`, types **Playback Stop**, **User Data Saved** et **Item Added**, éléments **Films** et **Épisodes**, **Send All Properties** coché, en-tête `Content-Type: application/json`.

Regarde un épisode : il apparaît dans `http://<ip>:5090/log` et sur BetaSeries en quelques secondes.

Le seuil de "vu" est celui de Jellyfin (réglage *Pourcentage maximal de reprise*, 90 % par défaut). Projet indépendant, non affilié à BetaSeries ni à Jellyfin. Licence MIT.
