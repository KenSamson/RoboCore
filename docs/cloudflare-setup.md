# Reaching a Pi's web pages from outside: Cloudflare setup (X2, X3)

The steps the owner does to open a RoboCore Pi's web pages to the
internet through a Cloudflare Tunnel (spec §22.12). The code side (X1)
is already on the Pi and changes nothing until the settings below say so.

`DOMAIN` below is the owner's domain (kept out of this public repo).
**All three Pis are on it** (One since 2026-12-10, Zero and Two since
2026-12-11; all live, owner's choice). **Start with "What's set up in
Cloudflare" at the end**: the list of tunnels, names, Access and the
security settings. One's tunnel was made in
the dashboard (steps 1-6 below); Zero's from the Pi itself ("Another Pi",
at the end), with no token copied anywhere. One's original setup: Its two names, both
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

With `members`, people tagged `statrep` also get the full-STATREP pages
(matrix, Reports in, review, enter for someone) on the public address once
signed in (`[web] outside_detail`, on by default; `./set_config.py web
outside_detail no` keeps them home / owners' address only). Owner pages
stay on the owners' address.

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

## Another Pi (done for RoboCore-Zero, 2026-12-11)

Each Pi gets its **own tunnel** and its own two names, `NAME.DOMAIN` and
`NAME-admin.DOMAIN`; the free plan allows several. This way is run from
the Pi's shell (the assistant can do it where it has passwordless sudo),
and the tunnel's credentials are made on the Pi and never shown anywhere.

1. On the Pi, as for One: `./set_config.py web tunnel yes --new`,
   `./set_config.py web outside off --new`.
2. Install `cloudflared` from Cloudflare's package source:

```bash
sudo mkdir -p --mode=0755 /usr/share/keyrings
curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg | sudo tee /usr/share/keyrings/cloudflare-main.gpg >/dev/null
echo "deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main" | sudo tee /etc/apt/sources.list.d/cloudflared.list
sudo apt-get update && sudo apt-get install -y cloudflared
```

3. `cloudflared tunnel login` prints a `dash.cloudflare.com/argotunnel...`
   link. Open it in a browser signed in to Cloudflare, pick DOMAIN,
   **Authorize**. `~/.cloudflared/cert.pem` appears on the Pi. It lets
   that Pi make tunnels and DNS names on DOMAIN: keep it there, never
   print or copy it.
4. The tunnel and its config (NAME is `zero` for Zero). `tunnel create`
   prints the tunnel id and writes `~/.cloudflared/<id>.json`:

```bash
cloudflared tunnel create robocore-NAME
sudo mkdir -p /etc/cloudflared
sudo install -m 600 ~/.cloudflared/<id>.json /etc/cloudflared/<id>.json
sudoedit /etc/cloudflared/config.yml        # the five settings below
sudo cloudflared --config /etc/cloudflared/config.yml tunnel ingress validate
cloudflared tunnel route dns robocore-NAME NAME.DOMAIN
```

   `/etc/cloudflared/config.yml`:

```yaml
tunnel: <id>
credentials-file: /etc/cloudflared/<id>.json
no-autoupdate: true
ingress:
  - hostname: NAME.DOMAIN
    service: http://127.0.0.1:8080
  - hostname: NAME-admin.DOMAIN
    service: http://127.0.0.1:8080
  - service: http_status:404
```

5. **Access before the admin name exists** (dashboard, Zero Trust):
   Access controls, Applications, Create new application, Self-hosted.
   Subdomain `NAME-admin`, domain DOMAIN, **Add existing policy**:
   `owners` (the same reusable policy One's uses), name `NAME-admin`,
   session 24 h, Create. Then
   `cloudflared tunnel route dns robocore-NAME NAME-admin.DOMAIN`.
6. Start it and open it up:

```bash
sudo cloudflared --config /etc/cloudflared/config.yml service install
./set_config.py web admin_host NAME-admin.DOMAIN --new
./set_config.py web outside members
```

7. Check from outside (`curl` from anywhere, or a phone off Wi-Fi):
   `https://NAME.DOMAIN/` shows "Home - RoboCore-NAME";
   `https://NAME.DOMAIN/owner` is refused (403);
   `https://NAME-admin.DOMAIN/` goes to Cloudflare's sign-in first.
   `bash check_live.sh`: the "Outside" section all ok.

Undo: `sudo cloudflared service uninstall`, `cloudflared tunnel delete
robocore-NAME`, then delete the two DNS names and the Access application
in the dashboard.

## What's set up in Cloudflare (inventory, 2026-12-11)

Everything below is on the owner's Cloudflare account, domain `DOMAIN`
(free plan). The assistant set up Zero's and Two's parts and the
security settings, in the owner's Chrome (already signed in), with the
owner's go-ahead. Dashboard paths are as of 2026-12; Cloudflare moves
menus now and then.

| Pi | Tunnel | Made | Public name | Owners' name (Access) | Where the credentials live |
|---|---|---|---|---|---|
| One | `robocore-one` | dashboard (token) | `one.DOMAIN` | `one-admin.DOMAIN`, app `one-admin` | `/etc/cloudflared/token` |
| Zero | `robocore-zero` | on the Pi (`cloudflared tunnel login/create`) | `zero.DOMAIN` | `zero-admin.DOMAIN`, app `zero-admin` | `/etc/cloudflared/<id>.json` + `config.yml`; login cert `~/.cloudflared/cert.pem` |
| Two | `robocore-two` | on the Pi, without sudo, then one owner script | `two.DOMAIN` | `two-admin.DOMAIN`, app `two-admin` | same as Zero |

All three Access applications use the one reusable policy **`owners`**
(Allow, the owners' emails, one-time PIN by email, 24 h sessions). To add
or remove an owner's email, change that policy once (Zero Trust, Access
controls, Policies): it applies to all three.

Never print or copy: the token on One, the `.json` credentials, any
`cert.pem` (it can make tunnels and DNS names on the domain).

**Zone settings** (domain `DOMAIN`, not per tunnel):

| Where | Setting | Why |
|---|---|---|
| SSL/TLS, Edge Certificates | **Always Use HTTPS** on | `http://` gets a 301 to `https://`. The bots never redirect themselves, so no loop |
| same | **HSTS** on: max-age 6 months, includeSubDomains on, **preload off**, No-Sniff on | browsers refuse plain HTTP for the domain for 6 months after a visit. Preload stays off: it's near impossible to undo. To turn off: set max-age 0 first and wait, then disable |
| Security, Security rules, Rate limiting rules (free plan: 1 rule) | **`RoboCore sign-in rate limit`**: URI path in `/login`, `/login/code`, `/reset`; 10 requests per 10 s per IP; Block for 10 s | slows password guessing from one address; the bot's own account lockout still applies behind it. Tried: a burst of 40 got 11 through, 29 got 429 |

Check from anywhere:

```
curl -sI https://zero.DOMAIN/ | grep -i -E "strict-transport|nosniff"
curl -s -o /dev/null -w "%{http_code} %{redirect_url}\n" http://zero.DOMAIN/
curl -s -o /dev/null -w "%{http_code}\n" https://zero.DOMAIN/owner        # 403
curl -s -o /dev/null -w "%{redirect_url}\n" https://zero-admin.DOMAIN/    # Cloudflare Access sign-in
```

## A Pi without passwordless sudo (done for Two, 2026-12-11)

Same as "Another Pi", but the assistant does every step that needs no
root, and the owner runs one script:

1. A temporary `cloudflared` in the user's home (no root):
   `curl -fsSL -o ~/.local/bin/cloudflared https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-arm64`
   (Cloudflare's official release), `chmod 755`.
2. With it: `tunnel login` (authorize in the browser), `tunnel create
   robocore-NAME`, `~/.cloudflared/config.yml` with `credentials-file:
   /etc/cloudflared/<id>.json` (where it will live), `tunnel route dns`
   for `NAME.DOMAIN`; the Access application; `tunnel route dns` for
   `NAME-admin.DOMAIN`; `set_config.py web tunnel yes` / `outside off`.
3. A script `~/finish-tunnel.sh` for the owner: adds Cloudflare's package
   source, installs `cloudflared`, copies the `.json` (600) and
   `config.yml` to `/etc/cloudflared/`, `service install`. The owner runs
   `sudo bash ~/finish-tunnel.sh`.
4. Then the assistant: `set_config.py web outside members`, `admin_host`,
   tests from outside, and deletes the temporary binary and the script.
