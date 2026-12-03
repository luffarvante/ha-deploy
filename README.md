# HA Deploy

Minimal Home Assistant app for pulling config from Git, committing and pushing
local changes, and checking the configuration (build on device, ingress UI,
host config mapping, watchdog).

## Install
1. In Home Assistant: **Settings → Apps → Repositories**.
2. Add this repository's URL.
3. Install **HA Deploy** → Start.
4. Open **Deploy** from the sidebar (or mobile app).

## Setup (deploy key)
Before using status checks, copy the server's deploy key to `/share`:

1. On the HA server, copy the private key (e.g. `/data/.ssh/id_ed25519`)
   to `/share/ha-deploy-key`.
2. Restart the HA Deploy app. It loads the key into `/data/id_ed25519`
   (mode 600) and uses it for `git fetch`.

The deploy key is repository-scoped (only the HA config repo), so the app
cannot push to your other repos. Pulling only needs read access; committing
and pushing need write access to that repository.

## Status check
On page load the app runs `git fetch` + `git status` and shows the current
state and whether a pull is allowed. Use **Refresh** to re-run.

## Check config
Click **Run config check** to validate the Home Assistant configuration
without restarting anything. A failure shows the check log. This is
independent of pulling, so it works while Home Assistant is running.

## Pull & restart
Click **Pull & restart** to pull the latest config from Git into the server.
This triggers a full backup first, then stops HA, pulls, and starts HA. If
gate #2, the pull, or verify fails after HA stops, the app attempts one
restart. If the final start fails, it retries once and reports that the core
is not running. The button is only enabled when the status gate passes (no
unpushed commits, no modified tracked files).

## Commit & push
The commit & push panel lists every changed path, including untracked files
and deletions. Select whole files with the checkboxes (nothing is selected
initially), optionally click a path to load its diff, edit the commit message,
and click **Commit & push selected**.

Only the selected paths are staged and committed; unrelated staged changes stay
staged. Committed changes use the fixed identity `HA Deploy
<ha-deploy@localhost>`. Existing unpushed commits are pushed too. A failed push
keeps the local commit and offers **Retry push**. If the repository changes
after the preview, committing is rejected until the preview is refreshed.

## Frontend build
The UI is Elm 0.19.1. The compiled `main.js` is committed, so the runtime image
needs neither Elm nor Node. After frontend changes, rebuild from `frontend/`:

```bash
elm make src/Main.elm --optimize --output=../ha_deploy/rootfs/app/web/main.js
```

## Credit
Derived from [hassio-addons/addon-ssh](https://github.com/hassio-addons/addon-ssh) (MIT).
