# MusicBridge

Slack bot for `#song-of-the-day` (`C0AKY4466RZ`). When someone posts a Spotify or Apple Music track link, it replies in the thread with the same track on the other platform.

Replaces the old Pipedream workflow (Pipedream Workflows shut down in Dec 2026).

The bot runs on a Raspberry Pi as a systemd service and uses Slack Socket Mode. The Pi connects out to Slack, so it needs no public URL and no open ports.

## Files

| File | Purpose |
|---|---|
| `musicbridge.py` | The bot |
| `requirements.txt` | Python dependencies |
| `.env.example` | Template for secrets; committed, contains no values |
| `.env` | Real secrets; gitignored, never commit |
| `slack-manifest.yml` | Slack app definition |
| `musicbridge.service` | systemd unit for the Pi |

## 1. Secrets (`.env`)

| Variable | Where to get it |
|---|---|
| `SLACK_BOT_TOKEN` | Slack app, Install App, Bot User OAuth Token (`xoxb-...`) |
| `SLACK_APP_TOKEN` | Slack app, Basic Information, App-Level Tokens, scope `connections:write` (`xapp-...`) |
| `SPOTIFY_CLIENT_ID` / `SPOTIFY_CLIENT_SECRET` | developer.spotify.com, Dashboard, your app, Settings |
| `CHANNEL_ID` | Default `C0AKY4466RZ` |
| `MARKET` | Default `CZ` |

```bash
cp .env.example .env && chmod 600 .env
```

## 2. Slack app (one-time)

1. Go to api.slack.com/apps, choose Create New App, then From a manifest. Pick the company workspace and paste in `slack-manifest.yml`.
2. In Basic Information, under App-Level Tokens, generate a token with scope `connections:write`. Put it in `.env` as `SLACK_APP_TOKEN`.
3. In Install App, install to the workspace. If it shows "Request to Install", a workspace admin has to approve it. Put the bot token in `.env` as `SLACK_BOT_TOKEN`.
4. In Slack, run `/invite @MusicBridge` in `#song-of-the-day`.

Scopes: `channels:history` and `chat:write`. Event: `message.channels`.

## 3. Deploy to the Pi (from the laptop)

Set the host once:

```bash
PI=pi@raspberrypi.local
```

Copy the files:

```bash
ssh $PI 'mkdir -p ~/musicbridge' && scp musicbridge.py requirements.txt musicbridge.service .env $PI:~/musicbridge/ && ssh $PI 'chmod 600 ~/musicbridge/.env'
```

Install the dependencies:

```bash
ssh $PI 'cd ~/musicbridge && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt'
```

Optional: test in the foreground (Ctrl+C to stop):

```bash
ssh -t $PI 'cd ~/musicbridge && set -a && . ./.env && set +a && .venv/bin/python musicbridge.py'
```

Install and start the service. It starts on boot and restarts after crashes:

```bash
ssh $PI 'sudo cp ~/musicbridge/musicbridge.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now musicbridge'
```

If the Pi user isn't `pi`, edit `User=` and the paths in `musicbridge.service` first.

## Operate

| Action | Command |
|---|---|
| Status | `ssh $PI 'systemctl status musicbridge'` |
| Logs (live) | `ssh -t $PI 'journalctl -u musicbridge -f'` |
| Restart | `ssh $PI 'sudo systemctl restart musicbridge'` |
| Stop | `ssh $PI 'sudo systemctl stop musicbridge'` |

To update the code, copy `musicbridge.py` (or `.env`) again, then restart:

```bash
scp musicbridge.py $PI:~/musicbridge/ && ssh $PI 'sudo systemctl restart musicbridge'
```

## Troubleshooting

- Bot doesn't reply: check that it's in the channel (`/invite`) and read the logs.
- `invalid_auth` / `not_authed`: a wrong Slack token in `.env`.
- Spotify 400/401: a wrong client ID or secret, or the secret was rotated.
- "No counterpart found" in the logs: the track isn't on the other platform in the `CZ` market.
