# MusicBridge

A Slack bot that watches one channel. When someone posts a Spotify or Apple Music track link, it replies in the thread with the same track on the other platform.

## How it works

```
Host (e.g. Raspberry Pi)  --outbound WebSocket, wss://, 443-->  Slack
          \--outbound HTTPS-->  Spotify API / iTunes Search API
```

- The bot uses [Slack Socket Mode](https://api.slack.com/apis/socket-mode). The host opens the connection to Slack, so it needs no public URL, open ports or VPN. Any always-on Linux machine with internet access works.
- Spotify links are matched to Apple Music through the public iTunes Search API, which needs no key. Apple Music links are matched to Spotify through the Spotify Web API, which needs a free developer app.
- Only track links are handled; albums and playlists are ignored.
- Messages posted while the bot is offline are not processed later.

## Files

| File | Purpose |
|---|---|
| `musicbridge.py` | The bot |
| `requirements.txt` | Python dependencies |
| `.env.example` | Configuration template; copy it to `.env` |
| `slack-manifest.yml` | Slack app definition |
| `musicbridge.service` | systemd unit for running on a Linux host |
| `icon.svg` / `icon.png` | App icon; upload the PNG in Slack under Basic Information, then Display Information |

## Prerequisites

- A Slack workspace where you can create apps, or an admin who can approve one.
- A Spotify account.
- A Linux host with Python 3.10+ and systemd, for example a Raspberry Pi with Raspberry Pi OS, reachable over SSH.

## Setup

### 1. Spotify app

1. Sign in at [developer.spotify.com/dashboard](https://developer.spotify.com/dashboard) and choose **Create app**.
2. Fill in any name and description. Use `http://127.0.0.1:8080/callback` as the redirect URI; it's required but not used. Tick **Web API**.
3. Open the app's **Settings** and copy the **Client ID** and **Client Secret**.

### 2. Slack app

1. Sign in to the target workspace in your browser and open [api.slack.com/apps](https://api.slack.com/apps).
2. Choose **Create New App**, then **From a manifest**, pick the workspace, and paste in `slack-manifest.yml`.
3. In **Basic Information**, under **App-Level Tokens**, choose **Generate**. Add the scope `connections:write` and copy the `xapp-...` token.
4. In **Install App**, choose **Install to Workspace** and copy the **Bot User OAuth Token** (`xoxb-...`).

The manifest sets bot scopes `channels:history` and `chat:write`, the event `message.channels`, and turns Socket Mode on.

#### If your workspace requires admin approval

Step 4 then shows **Request to Install**. Send the request with a short description. Example:

> Bot for #<channel>: when a Spotify/Apple Music track link is posted, it replies in the thread with the link for the other platform. Scopes: channels:history, chat:write. Uses Socket Mode (no public endpoint).

Once an admin approves it, return to **Install App** and install.

If you can't create apps at all, ask a workspace admin to create one from `slack-manifest.yml`.

On Enterprise Grid, an org admin approves the app and you pick which workspace to install it in.

### 3. Configuration

```bash
cp .env.example .env && chmod 600 .env
```

| Variable | Value |
|---|---|
| `SLACK_BOT_TOKEN` | `xoxb-...` from Slack step 4 |
| `SLACK_APP_TOKEN` | `xapp-...` from Slack step 3 |
| `SPOTIFY_CLIENT_ID` | From Spotify step 3 |
| `SPOTIFY_CLIENT_SECRET` | From Spotify step 3 |
| `CHANNEL_ID` | ID of the channel to watch: in Slack, open the channel name, then the ID is at the bottom of the **About** tab |
| `MARKET` | Two-letter country code for catalog lookups, e.g. `CZ`, `US`, `DE` |

`.env` holds secrets. Never commit it, and keep it readable only by the owner (`chmod 600`).

### 4. Deploy

These commands run from your machine, in this folder. Set the host once per shell:

```bash
HOST=pi@raspberrypi.local
```

Copy the files:

```bash
ssh $HOST 'mkdir -p ~/musicbridge' && scp musicbridge.py requirements.txt musicbridge.service .env $HOST:~/musicbridge/ && ssh $HOST 'chmod 600 ~/musicbridge/.env'
```

Install the dependencies:

```bash
ssh $HOST 'cd ~/musicbridge && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt'
```

Optionally, run it in the foreground to test (Ctrl+C to stop):

```bash
ssh -t $HOST 'cd ~/musicbridge && set -a && . ./.env && set +a && .venv/bin/python musicbridge.py'
```

`musicbridge.service` assumes the user `pi` and the folder `/home/pi/musicbridge`. If your host differs, edit `User=`, `WorkingDirectory=`, `EnvironmentFile=` and `ExecStart=` first.

Install and start the service. It then starts on boot and restarts after crashes:

```bash
ssh $HOST 'sudo cp ~/musicbridge/musicbridge.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now musicbridge'
```

### 5. Test

1. In the target channel, run `/invite @MusicBridge`.
2. Post a Spotify track link. The bot should reply in the thread with an Apple Music link.
3. Post an Apple Music track link. It should reply with a Spotify link.

## Operate

| Action | Command |
|---|---|
| Status | `ssh $HOST 'systemctl status musicbridge'` |
| Live logs | `ssh -t $HOST 'journalctl -u musicbridge -f'` |
| Restart | `ssh $HOST 'sudo systemctl restart musicbridge'` |
| Stop and disable | `ssh $HOST 'sudo systemctl disable --now musicbridge'` |

To update the code or configuration, copy the changed file, then restart:

```bash
scp musicbridge.py $HOST:~/musicbridge/ && ssh $HOST 'sudo systemctl restart musicbridge'
```

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| No reply | Bot not invited to the channel, wrong `CHANNEL_ID`, or the service is down; check the logs |
| `invalid_auth` / `not_authed` | Wrong or revoked Slack token |
| `not_in_channel` | Bot not invited to the channel |
| Spotify 400/401 | Wrong client ID or secret |
| "No counterpart found" in the logs | Track isn't available on the other platform in `MARKET`, or the search didn't match |
