# Reaching a Pi's web pages from outside: Cloudflare setup (X2, X3)

The steps the owner does to open a RoboCore Pi's web pages to the
internet through a Cloudflare Tunnel (spec §22.12). The code side (X1)
is already on the Pi and changes nothing until the settings below say so.

`DOMAIN` below is the owner's domain (kept out of this public repo).
**Only RoboCore-One is on it** (owner, 2026-12-10). Its two names, both
under the one domain and both covered by Cloudflare's free certificate:
`one.DOMAIN` (everyone) and `one-admin.DOMAIN` (owners, behind
Cloudflare Access). Other Pis stay home-network only; they federate with
One over Reticulum, which doesn't need the domain.

**Order matters.** `[web] tunnel` must be `yes` *before* `cloudflared`
starts: with it off, a tunnel visitor would count as being at home.
`check_live.sh` reports that as a PROBLEM.

## 1. On the Pi first (the assistant can do this over SSH)

```
cd ~/RoboCore
./set_config.py web tunnel yes --new
./set_config.py web outside off --new
```

Nothing changes for people at home. Requests from the Pi itself now count
as outside, and `outside off` refuses them.

## 2. The tunnel (Cloudflare dashboard)

1. If the domain was bought somewhere other than Cloudflare: add it to
   Cloudflare (Add a domain, Free plan) and change the nameservers at the
   registrar to the two Cloudflare gives. Wait until it shows **Active**.
2. Open **Zero Trust** (left menu). The first time, pick a team name and
   the **Free** plan (asks for a card; Free isn't charged).
3. **Networks → Tunnels → Create a tunnel** (Cloudflare renames these
   menus now and then; it may say Networking or Connectors). Type
   **Cloudflared**, name it `robocore-one`.
4. **Install connector**: choose **Debian** and **arm64-bit**. The page
   shows commands (add the Cloudflare package source, install
   `cloudflared`, then `sudo cloudflared service install <long token>`).
   **Don't run them yet**; leave the page open and do step 3 first.
   The token is a password for the tunnel: don't paste it anywhere but
   the Pi's shell.

## 3. Cloudflare Access for the owners' address (before it exists)

1. Zero Trust → **Settings → Authentication → Login methods**: make sure
   **One-time PIN** is there (add it if not).
2. **Access → Applications → Add an application → Self-hosted**.
   Name `RoboCore-One owners`, domain `one-admin.DOMAIN`, session 24 h.
3. Policy: name `owners`, action **Allow**, Include → **Emails** → your
   email (and other owners'). Login method: One-time PIN. Save.

Now `one-admin.DOMAIN` asks for an emailed code before anything reaches
the Pi, and then the bot still asks for your password and mesh code.

## 4. Install cloudflared on the Pi (you, in the Pi's shell)

Run the commands from step 2.4 as shown on that page (they need sudo).
Then:

```
systemctl is-active cloudflared
```

should say `active`. Back on the dashboard the connector shows
**Healthy** / connected.

## 5. The addresses (dashboard, the tunnel's routes / public hostnames)

Add two published application routes on the `robocore-one` tunnel:

| Subdomain | Domain | Service |
|---|---|---|
| `one` | DOMAIN | HTTP, `127.0.0.1:8080` |
| `one-admin` | DOMAIN | HTTP, `127.0.0.1:8080` |

Use `127.0.0.1`, not `localhost` (Gunicorn listens on IPv4 only).
Cloudflare makes the DNS records and the certificate by itself.

## 6. Open it up in stages (X3; the assistant can set these)

```
./set_config.py web admin_host one-admin.DOMAIN --new
./set_config.py web outside public
```

Try from a phone **off Wi-Fi**: `https://one.DOMAIN` shows Home and the
Board; sign-in says "From home only". Then:

```
./set_config.py web outside members
```

Sign in from the phone (password, then the code on your radio). Then
`https://one-admin.DOMAIN`: Cloudflare's email code first, then the bot's
sign-in; the Owner pages open there.

Optional: signed-out STATREPs from outside (spam risk; capped at 30 a day):
`./set_config.py web outside_anonymous yes --new`.

## Checking and undoing

- `bash ~/RoboCore/check_live.sh`: the "Outside" section shows whether
  `cloudflared` runs, is connected, its memory, and the settings.
- Close it at once: `./set_config.py web outside off` (within a minute),
  or `sudo systemctl stop cloudflared`.
- Remove it: `sudo cloudflared service uninstall`, then delete the tunnel
  in the dashboard. Leave `[web] tunnel yes` until `cloudflared` is gone.
- Logs: `journalctl -u cloudflared -n 50`; the bot's own: `logs/web.log`
  ("outside refused ..." lines, visitor addresses).
