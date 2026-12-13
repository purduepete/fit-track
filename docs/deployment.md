# Live deployment

FitTrack runs on jimbrownhome1 as solution `fit-track`, using PostgreSQL database
`fit_track` and schema `public`. The app root is
`C:\ProgramData\SolutionDeploy\apps\fit-track`; its task is
`\HeadlongLabs\SolutionDeploy-fit-track`. The existing `sd-fittrack` Windows account
and `sd_fittrack_*` PostgreSQL roles keep their original names.

The public address is https://fit-track.headlonglabs.com/. It requires Microsoft
sign-in through Cloudflare Access. The Google Drive uploader runs on the same host as
`\HeadlongLabs\SolutionDeploy-fit-track-upload-watcher` from
`C:\ProgramData\SolutionDeploy\apps\fit-track\upload-watcher\backend` and posts to
http://127.0.0.1:8791. It runs only while JimBrown is signed in, because `G:` is a
per-user Google Drive mount.

When an Access session expires, the sign-in link uses the protected
`/api/access-login` route to load the current app shell without the service
worker's navigation fallback. The app restores the previous route after
authentication. Sign-in stays in the same tab, except when Fit Track is embedded.
Cloudflare's `/cdn-cgi/` routes, including `/cdn-cgi/access/authorized`, are
excluded from the service worker's navigation fallback so Safari lets the
network complete authentication. A browser running an older worker may need
its Fit Track website data cleared once after this fix is deployed.

The optional Strava sync runs in the existing app process, including after a
startup with nobody signed in. It needs no extra task or Cloudflare route.
Keep its mutable OAuth credentials at
`C:\ProgramData\SolutionDeploy\apps\fit-track\shared\secrets\strava\tokens.json`,
with Modify access for the `sd-fittrack` account and no access for ordinary
users. Set `STRAVA_TOKEN_FILE` to that path in the protected `app.env`, then
restart the app. See [Strava authorization and import behavior](data-pipeline.md#direct-zwift-import-through-strava).
Do not enable it until the independent database-write review passes.

Public OAuth information is at `/oauth/` and `/oauth/privacy.html`, served from
`frontend/public/oauth`. These pages describe the planned personal Drive importer;
publishing them does not enable that importer or change the watcher's logon requirement.
Only `/oauth/*` bypasses Cloudflare Access, through a separate path-specific application
managed by `solution-deploy\scripts\Set-CloudflareHostnames.ps1 -PublishFitTrackOAuthPages`.
The dashboard and APIs remain protected. The authorized Google app domain is
`headlonglabs.com`; its homepage and privacy URLs use the public paths above.

The watcher's `backend\scripts\run-watcher-hidden.vbs` launches
`C:\ProgramData\SolutionDeploy\runtime\powershell\7\pwsh.exe` explicitly.
This dedicated runtime is independent of desktop PowerShell updates. Update it
using `solution-deploy\scripts\Update-DeploymentPowerShell.ps1` from elevated
Windows PowerShell on the host. No watcher path change is required.
A bare `pwsh.exe` can resolve to the WindowsApps
alias and fail with VBScript error `800A0046` (Permission denied) at startup.
The wrapper waits for the watcher and returns its exit code to Task Scheduler.

The repository is https://github.com/purduepete/fit-track. Migration backups and
protected evidence are in
`C:\ProgramData\SolutionDeploy\archives\fit-track-migration-20261018` on the host.
