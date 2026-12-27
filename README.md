<h1 align="center">jellyfin-betaseries-sync</h1>

<p align="center">
  <b>Watch in Jellyfin → marked as seen on BetaSeries.</b> Automatically, on every device, for every user.
</p>

<p align="center">
  <a href="https://github.com/aedhx/jellyfin-betaseries-sync/actions/workflows/docker.yml"><img alt="Build" src="https://github.com/aedhx/jellyfin-betaseries-sync/actions/workflows/docker.yml/badge.svg"></a>
  <a href="https://github.com/aedhx/jellyfin-betaseries-sync/releases/latest"><img alt="Release" src="https://img.shields.io/github/v/release/aedhx/jellyfin-betaseries-sync?logo=github"></a>
  <a href="https://github.com/aedhx/jellyfin-betaseries-sync/pkgs/container/jellyfin-betaseries-sync"><img alt="Docker image" src="https://img.shields.io/badge/ghcr.io-aedhx%2Fjellyfin--betaseries--sync-2496ED?logo=docker&logoColor=white"></a>
  <img alt="Platforms" src="https://img.shields.io/badge/amd64%20%7C%20arm64%20%7C%20armv7-grey">
  <img alt="Image size" src="https://img.shields.io/badge/image-~30%20MB-success">
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/badge/license-MIT-blue"></a>
</p>

<p align="center">
  <a href="#setup-5-minutes">Setup</a> ·
  <a href="#let-an-ai-assistant-install-it-for-you">AI-assisted install</a> ·
  <a href="#scheduled-synchronisations-optional">Scheduled syncs</a> ·
  <a href="#configuration">Configuration</a> ·
  <a href="#version-française">🇫🇷 Français</a>
</p>

---

## ✨ What it does

| | Jellyfin → BetaSeries | BetaSeries → Jellyfin |
|---|---|---|
| 👁️ **Watched** | episode or movie finished (or ticked by hand) → marked *seen* | your BetaSeries history → *played* in Jellyfin |
| ↩️ **Un-watched** | un-tick in Jellyfin → *unseen* on BetaSeries | |
| 📥 **Downloaded** | new episode in the library (Sonarr, Seerr...) → *downloaded* on BetaSeries, show followed automatically | |
| ⭐ **Ratings** | your Jellyfin rating → note /5 on BetaSeries | |
| 📺 **Next up** | | playlist *À voir (BetaSeries)* with the next unseen episode of each followed show |
| 🔁 **Requests** | | new follow / movie to see on BetaSeries → request in **Seerr** |
| 📦 **Archive** | | show archived on BetaSeries → unmonitored in **Sonarr** |
| 📨 **Digest** | | weekly Telegram message with new shows not on your server |

- One tiny container, **Python standard library only**, no database, ~30 MB image, runs on x86 and Raspberry Pi.
- Events come from the official **Jellyfin Webhook plugin**: nothing to install inside Jellyfin besides that plugin.
- **Multi-user**: every Jellyfin user links their own BetaSeries account with OAuth (or share one *default* account).
- Episodes matched by **TVDB id** (with fallback on series + season/episode), movies by **TMDB** or **IMDb** id.
- Status page with linked accounts, scheduler state and recent activity.
- A ready-made **prompt** to let an AI assistant (Claude Code and the like) do the whole installation for you.

## How it works

```mermaid
flowchart LR
    TV[📺 Moonfin / TV app]
    Phone[📱 Phone / web]
    JF[(Jellyfin)]
    WH[Webhook plugin]
    SVC[jellyfin-betaseries-sync<br/>:5090]
    BS[(BetaSeries)]
    SEERR[Seerr]
    SONARR[Sonarr]
    TV --> JF
    Phone --> JF
    JF --> WH
    WH -- "PlaybackStop · UserDataSaved · ItemAdded" --> SVC
    SVC -- "seen · downloaded · note" --> BS
    BS -. "history · follows · to-see list" .-> SVC
    SVC -. "played flags · playlist" .-> JF
    SVC -. "requests" .-> SEERR
    SVC -. "unmonitor archived" .-> SONARR
```

Solid arrows are real-time (webhook); dotted arrows are the optional scheduled tasks.

Jellyfin fires `PlaybackStop` with `PlayedToCompletion=true` once a video reaches its "played" threshold (Jellyfin setting *Max resume percentage*, 90 % by default), and `UserDataSaved` when the watched flag is toggled by hand. The service turns those into `POST /episodes/watched` or `POST /movies/movie` calls on BetaSeries.

## Setup (5 minutes)

> **TL;DR** — create a BetaSeries API key → `docker compose up -d` → open `/auth` → point the Jellyfin Webhook plugin at `/webhook`. Details below.


### 1. Create the BetaSeries application (API key)

The service talks to BetaSeries through its public API, which requires an application key tied to your BetaSeries account. It is free and takes two minutes. One key is enough for the whole household: every Jellyfin user then authorizes *their own* BetaSeries account through this key.

1. Log in on <https://www.betaseries.com> with the account that owns the key (any account works).
2. Open <https://www.betaseries.com/api/> and click **Créer une clé** / **Create a key** (also reachable from your profile: *Paramètres → API → Mes applications*).
3. Fill in the form:

   | Field | What to put |
   |---|---|
   | Name | anything, e.g. `Jellyfin sync` (it is shown on the authorization screen) |
   | Description | optional, e.g. `Marks episodes watched in Jellyfin` |
   | Website / URL | the address of this service, e.g. `http://192.168.1.10:5090` |
   | **Redirect URL** (callback) | **exactly** `<PUBLIC_URL>/auth/callback`, e.g. `http://192.168.1.10:5090/auth/callback` |

   The redirect URL must match character for character what the service uses (`PUBLIC_URL` + `/auth/callback`, or `BS_REDIRECT_URI` if you set it). A plain `http://` local address is accepted by BetaSeries.
4. Validate. BetaSeries shows two values:
   - **Clé API** (API key) — 12 hexadecimal characters → `BS_CLIENT_ID`
   - **Clé secrète (pour OAuth 2.0)** (secret key) — 32 characters → `BS_CLIENT_SECRET`

   Copy both into your `.env`. The secret can be regenerated later from the same page if it leaks.

Common problems:

- *"redirect_uri invalide"* on the BetaSeries page → the redirect URL in the application does not match `PUBLIC_URL/auth/callback` (check the port, a trailing slash, http vs https).
- The authorization page works but the service says *Authorization failed* → wrong `BS_CLIENT_SECRET`, or the service cannot reach `api.betaseries.com` (DNS / outgoing firewall).
- Accessing the service through a reverse proxy or Tailscale → set `PUBLIC_URL` to that external address and use the same value in the BetaSeries application.

### 2. Run the service

```bash
mkdir jellyfin-betaseries-sync && cd jellyfin-betaseries-sync
curl -O https://raw.githubusercontent.com/aedhx/jellyfin-betaseries-sync/main/docker-compose.yml
curl -o .env https://raw.githubusercontent.com/aedhx/jellyfin-betaseries-sync/main/.env.example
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

## 🤖 Let an AI assistant install it for you

If you use an AI coding assistant that can run commands on your machine or NAS (Claude Code, Codex, Cursor...), paste the prompt below. It knows the whole procedure and will ask you only for what it cannot guess.

<details>
<summary>Copy-paste prompt (English)</summary>

```text
Install and configure "jellyfin-betaseries-sync" (https://github.com/aedhx/jellyfin-betaseries-sync) on my setup.
It is a small Docker service that marks what I watch in Jellyfin as watched on BetaSeries.

Work step by step, show me each command before running anything that changes my system, and never print secrets back to me.

1. Ask me where Jellyfin runs (URL), where Docker is available (same host? NAS? which docker compose command works there), and the LAN IP of that host. Check that Jellyfin answers at /System/Info/Public.
2. Create a folder (e.g. ~/docker/betaseries-sync or /volume1/docker/betaseries-sync), download docker-compose.yml and .env.example from the repository into it, rename .env.example to .env.
3. Tell me how to create the BetaSeries application: betaseries.com/api -> "Create a key", redirect URL exactly http://<host-ip>:5090/auth/callback. Ask me to put the API key and the secret into .env myself (BS_CLIENT_ID, BS_CLIENT_SECRET), then set PUBLIC_URL=http://<host-ip>:5090 in .env.
4. Create a dedicated Jellyfin API key (Dashboard > API Keys, or POST /Auth/Keys?app=betaseries-sync with an admin token) and set JF_URL and JF_API_KEY in .env.
5. Start the container (docker compose up -d) and check http://<host-ip>:5090/health returns "configured": true.
6. Open http://<host-ip>:5090/auth for me to authorize my BetaSeries account, then confirm /health lists the linked account.
7. In Jellyfin, make sure the official "Webhook" plugin is installed (Jellyfin Stable repository; install it through the dashboard or the /Packages API and restart Jellyfin), then add a Generic destination: URL http://<host-ip>:5090/webhook, notification types Playback Stop + User Data Saved + Item Added, item types Movies + Episodes, "Send All Properties" checked, header Content-Type: application/json. You may do this through the plugin configuration API (/Plugins/71552a5a5c5c4350a2aeebe451a30173/Configuration, GenericOptions list).
8. Test: send a fake PlaybackStop payload for an episode I have already seen and show me the result in http://<host-ip>:5090/log.
9. Ask me which optional scheduled tasks I want (import BetaSeries history into Jellyfin, next-up playlist, follows/wishlist to Seerr, archive to Sonarr, weekly Telegram digest), set the matching variables in .env (DEFAULT_JELLYFIN_USER, SEERR_URL/SEERR_API_KEY, SONARR_URL/SONARR_API_KEY, TELEGRAM_*), restart the container and run each enabled task once with POST /tasks/run?task=<name>.
10. Finish with a short summary of what is running, the URLs to remember, and how to update the container later.
```

</details>

<details>
<summary>Prompt à copier-coller (français)</summary>

```text
Installe et configure "jellyfin-betaseries-sync" (https://github.com/aedhx/jellyfin-betaseries-sync) chez moi.
C'est un petit service Docker qui marque comme vu sur BetaSeries ce que je regarde dans Jellyfin.

Procède étape par étape, montre-moi chaque commande avant d'exécuter quoi que ce soit qui modifie mon système, et ne m'affiche jamais de secrets.

1. Demande-moi où tourne Jellyfin (URL), où Docker est disponible (même machine ? NAS ? quelle commande docker compose fonctionne) et l'IP locale de cette machine. Vérifie que Jellyfin répond sur /System/Info/Public.
2. Crée un dossier (ex. ~/docker/betaseries-sync ou /volume1/docker/betaseries-sync), télécharges-y docker-compose.yml et .env.example depuis le dépôt, renomme .env.example en .env.
3. Explique-moi comment créer l'application BetaSeries : betaseries.com/api -> "Créer une clé", URL de redirection exactement http://<ip-hôte>:5090/auth/callback. Demande-moi de mettre moi-même la clé API et le secret dans .env (BS_CLIENT_ID, BS_CLIENT_SECRET), puis renseigne PUBLIC_URL=http://<ip-hôte>:5090 dans .env.
4. Crée une clé API Jellyfin dédiée (Tableau de bord > Clés API, ou POST /Auth/Keys?app=betaseries-sync avec un jeton admin) et renseigne JF_URL et JF_API_KEY dans .env.
5. Démarre le conteneur (docker compose up -d) et vérifie que http://<ip-hôte>:5090/health renvoie "configured": true.
6. Ouvre http://<ip-hôte>:5090/auth pour que j'autorise mon compte BetaSeries, puis confirme que /health liste le compte lié.
7. Dans Jellyfin, assure-toi que le plugin officiel "Webhook" est installé (dépôt Jellyfin Stable ; via le tableau de bord ou l'API /Packages, puis redémarrage de Jellyfin), puis ajoute une destination générique : URL http://<ip-hôte>:5090/webhook, types Playback Stop + User Data Saved + Item Added, éléments Films + Épisodes, "Send All Properties" coché, en-tête Content-Type: application/json. Tu peux passer par l'API de configuration du plugin (/Plugins/71552a5a5c5c4350a2aeebe451a30173/Configuration, liste GenericOptions).
8. Teste : envoie un faux événement PlaybackStop pour un épisode que j'ai déjà vu et montre-moi le résultat dans http://<ip-hôte>:5090/log.
9. Demande-moi quelles tâches planifiées optionnelles je veux (import de l'historique BetaSeries dans Jellyfin, playlist "à voir", suivis et films à voir vers Seerr, archives vers Sonarr, digest Telegram hebdo), renseigne les variables correspondantes dans .env (DEFAULT_JELLYFIN_USER, SEERR_URL/SEERR_API_KEY, SONARR_URL/SONARR_API_KEY, TELEGRAM_*), redémarre le conteneur et lance chaque tâche activée une fois avec POST /tasks/run?task=<nom>.
10. Termine par un résumé de ce qui tourne, des URLs à retenir et de la façon de mettre à jour le conteneur plus tard.
```

</details>

## ⏱️ Scheduled synchronisations (optional)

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

## ⚙️ Configuration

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

## 📝 Notes and limits

- Matching relies on the TVDB / TMDB ids Jellyfin stores for your items. Series scraped with TheTVDB or TMDB providers work out of the box.
- Duplicate events within 10 minutes for the same item and user are ignored. BetaSeries itself ignores a second "watched" on an already watched episode.
- Tokens are stored as plain files under `data/tokens/` with mode 600. Keep the `data` folder private.
- Not affiliated with BetaSeries or Jellyfin.

## 🛠️ Development

```bash
python -m unittest discover -s tests -v
docker build -t jellyfin-betaseries-sync .
```

Pull requests welcome. Licensed under MIT.

---

<h1 id="version-française" align="center">🇫🇷 Version française</h1>

<p align="center"><b>Regardé dans Jellyfin → vu sur BetaSeries.</b> Automatiquement, sur tous tes appareils, pour chaque utilisateur.</p>

Marque automatiquement comme **vus sur BetaSeries** les épisodes et films que tu regardes dans **Jellyfin**, quel que soit le client (apps TV, téléphone, web, Moonfin, Infuse...). Décocher "vu" dans Jellyfin retire aussi le vu sur BetaSeries.

- Un seul petit conteneur (Python standard, image d'environ 30 Mo, fonctionne sur x86 et Raspberry Pi).
- S'appuie sur le **plugin Webhook officiel de Jellyfin** : rien à installer de plus côté serveur.
- **Multi-utilisateurs** : chaque utilisateur Jellyfin relie son propre compte BetaSeries (ou un compte "par défaut" partagé).
- Épisodes retrouvés par leur **identifiant TVDB**, avec repli sur la série + numéro d'épisode via l'API Jellyfin. Films par **TMDB** ou **IMDb**.
- **Dans les deux sens** : tâches planifiées optionnelles pour importer ton historique BetaSeries dans Jellyfin, maintenir une playlist "À voir", envoyer tes nouveaux suivis et films à voir vers Seerr, passer en non surveillé dans Sonarr les séries archivées, synchroniser les notes, et recevoir un digest hebdo sur Telegram (voir la section anglaise *Scheduled synchronisations*).
- **Statut "récupéré"** : quand Sonarr dépose un nouvel épisode dans Jellyfin (demandé via Seerr ou non), l'épisode est marqué récupéré sur BetaSeries et la série ajoutée à ton compte si tu ne la suis pas encore.

## Installation

1. **Crée l'application BetaSeries (clé API)**, gratuit, deux minutes, une seule clé pour toute la maison :
   - connecté à ton compte, ouvre <https://www.betaseries.com/api/> et clique **Créer une clé** (aussi accessible via *Paramètres → API → Mes applications*) ;
   - remplis le formulaire : **Nom** libre (ex. `Jellyfin sync`, il s'affiche sur l'écran d'autorisation), **Description** facultative, **URL du site** = l'adresse du service (ex. `http://192.168.1.10:5090`), **URL de redirection** = **exactement** `http://192.168.1.10:5090/auth/callback` (même adresse, même port, pas de barre finale) ;
   - valide : BetaSeries affiche la **Clé API** (12 caractères, à mettre dans `BS_CLIENT_ID`) et la **Clé secrète pour OAuth 2.0** (32 caractères, `BS_CLIENT_SECRET`). Le secret peut être régénéré depuis la même page s'il fuit.
   - Erreurs classiques : *redirect_uri invalide* = l'URL de redirection saisie chez BetaSeries ne correspond pas à `PUBLIC_URL/auth/callback` ; *Authorization failed* côté service = mauvais secret ou pas d'accès sortant vers `api.betaseries.com` ; accès via reverse proxy ou Tailscale = mets cette adresse externe dans `PUBLIC_URL` et dans l'application BetaSeries.
2. **Lance le service** : récupère `docker-compose.yml` et `.env.example` (à renommer `.env`), renseigne `BS_CLIENT_ID`, `BS_CLIENT_SECRET`, `PUBLIC_URL` (et de préférence `JF_URL` / `JF_API_KEY`), puis `docker compose up -d`. La page `http://<ip>:5090/` affiche l'état.
3. **Relie ton compte** : `http://<ip>:5090/auth` pour un compte commun, ou `http://<ip>:5090/auth?user=<utilisateur jellyfin>` pour un compte par utilisateur. BetaSeries demande l'autorisation, le jeton est mémorisé.
4. **Plugin Webhook de Jellyfin** : Tableau de bord → Extensions → Catalogue → **Webhook** (dépôt Jellyfin Stable), redémarre Jellyfin, puis ajoute une **destination générique** : URL `http://<ip>:5090/webhook`, types **Playback Stop**, **User Data Saved** et **Item Added**, éléments **Films** et **Épisodes**, **Send All Properties** coché, en-tête `Content-Type: application/json`.

Regarde un épisode : il apparaît dans `http://<ip>:5090/log` et sur BetaSeries en quelques secondes.

Le seuil de "vu" est celui de Jellyfin (réglage *Pourcentage maximal de reprise*, 90 % par défaut). Projet indépendant, non affilié à BetaSeries ni à Jellyfin. Licence MIT.
