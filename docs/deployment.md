# Live deployment

Since 12/25/2026 Fit Track runs on the OVHcloud VPS `headlonglabs-vps` as systemd service `fit-track`, on loopback
port 8791. Its settings are the `fit-track` entry in solution-deploy `vps/apps.json`; releases, backups and Cloudflare
publishing follow `vps/README.md` there.

| What | Where |
| --- | --- |
| Release (read-only, with its own `.venv`) | `/opt/fit-track/current` |
| Database (WAL) | `/var/lib/fit-track/fit-track.db` |
| Strava credentials (the app renews them) | `/var/lib/fit-track/strava/tokens.json` |
| `ATHLETE_BIRTH_DATE`, `ATHLETE_SEX` | `/etc/fit-track/app.env` |
| Log | `journalctl -u fit-track` |

The public address is https://fit-track.headlonglabs.com/ behind Cloudflare Access. The private address, which the
phone uploads to, is https://headlonglabs-vps.tail8ad282.ts.net:8791/. jimbrownhome pulls a checked copy of the
database every day. The copy doesn't include the Strava credentials: after a rebuild, authorize again with
`backend\scripts\Connect-Strava.ps1` and copy `tokens.json` to the VPS, owned by `fittrack` with mode 600.

Manage tokens on the VPS from `/opt/fit-track/current/backend`:

```bash
sudo -u fittrack env DATABASE_PATH=/var/lib/fit-track/fit-track.db ../.venv/bin/python -m scripts.token_admin list
```
When an Access session expires, the sign-in link uses the protected
`/api/access-login` route to load the current app shell without the service
worker's navigation fallback. The app restores the previous route after
authentication. Sign-in stays in the same tab, except when Fit Track is embedded.
Cloudflare's `/cdn-cgi/` routes, including `/cdn-cgi/access/authorized`, are
excluded from the service worker's navigation fallback so Safari lets the
network complete authentication. A browser running an older worker may need
its Fit Track website data cleared once after this fix is deployed.

The Strava sync runs in the app process. See
[Strava authorization and import behavior](data-pipeline.md#direct-zwift-import-through-strava). Never run two copies
of the app with the same credential file: each renewal replaces the refresh token.
Public OAuth information is at `/oauth/` and `/oauth/privacy.html`, served from
`frontend/public/oauth`. These pages describe the planned personal Drive importer;
publishing them does not enable that importer.
Only `/oauth/*` bypasses Cloudflare Access, through a separate path-specific application
managed by `solution-deploy\scripts\Set-CloudflareHostnames.ps1 -PublishFitTrackOAuthPages`.
The dashboard and APIs remain protected. The authorized Google app domain is
`headlonglabs.com`; its homepage and privacy URLs use the public paths above.

The previous deployment used PostgreSQL `fit_track` on jimbrownhome1. Its final dump is on jimbrownhome in
`archive\postgres-fit-track-20261225`.

The repository is https://github.com/purduepete/fit-track.
