#!/bin/bash
# How a running RoboCore Pi is doing right now (read-only; no sudo, stops
# nothing, sends nothing over the air).
#     bash ~/RoboCore/check_live.sh
# One line per item: ok / PROBLEM / WARN, then a count. Guide:
# docs/testing-guide.md. (check_setup.sh checks the setup; this checks
# that it's working.)
cd "$HOME/RoboCore" 2>/dev/null || { echo "PROBLEM no ~/RoboCore"; exit 1; }
bad=0; warn=0
ok()   { printf '  ok      %s\n' "$1"; }
prob() { printf '  PROBLEM %s  -> %s\n' "$1" "$2"; bad=$((bad+1)); }
note() { printf '  WARN    %s  -> %s\n' "$1" "$2"; warn=$((warn+1)); }
DB=data/robocore.db
q() { sqlite3 -readonly "$DB" "$1" 2>/dev/null; }
now=$(date +%s)

echo "== $(hostname)  $(date '+%F %T')  code $(git log --oneline -1 2>/dev/null | cut -c1-60)"
behind=$(git rev-list --count HEAD..origin/main 2>/dev/null)
[ "${behind:-0}" = 0 ] && ok "code is the last one fetched" || note "$behind commit(s) not pulled" "git pull, then restart the listener"

echo "== Services"
web=""; systemctl cat robocore-web >/dev/null 2>&1 && web=robocore-web   # once install_web.sh has run
for s in robocore-listener robocore-lxmf rnsd $web; do
    st=$(systemctl is-active "$s" 2>/dev/null)
    [ "$st" = active ] && ok "$s running (since $(systemctl show -p ActiveEnterTimestamp --value "$s" | cut -d' ' -f2-3))" \
        || prob "$s is $st" "sudo systemctl restart $s; journalctl -u $s -n 30"
done

echo "== Radio"
if [ -e /dev/ttyACM0 ]; then
    ok "radio plugged in (/dev/ttyACM0)"
    last=$(grep -E "listening on|connection problem|radio gone|disconnected" logs/listener.log | tail -1)
    case "$last" in
        *"listening on"*) ok "listener connected: ${last:20:60}" ;;
        "") note "no connect line in listener.log yet" "tail logs/listener.log" ;;
        *) prob "radio: ${last:20:80}" "tail -30 logs/listener.log" ;;
    esac
else
    note "no radio (/dev/ttyACM0 missing)" "fine on a Pi without a radio yet; LXMF still works"
fi

echo "== Federation (peers)"
hb=$(q "select value from config where topic='federation' and field='heartbeat_min'"); hb=${hb:-10}
peers=$(q "select tag || '|' || coalesce(last_seen, 0) from bots where trust='peer' order by tag")
if [ -z "$peers" ]; then
    note "no peers" "fine if this bot works alone (peer add TAG <address>)"
else
    for p in $peers; do
        tag=${p%%|*}; seen=${p##*|}; ago=$(( (now - seen) / 60 ))
        [ $((now - seen)) -le $((3 * hb * 60)) ] && ok "peer $tag up (seen ${ago} min ago)" \
            || prob "peer $tag DOWN (seen ${ago} min ago)" "is the other Pi on? check its robocore-lxmf and rnsd"
    done
    stuck=$(q "select count(*) from fed_out where state in ('queued','sending')")
    [ "${stuck:-0}" -le 5 ] && ok "messages to peers waiting: ${stuck:-0}" || note "${stuck} messages to peers waiting" "a peer is away; they go when it's back (7 days)"
fi

echo "== Queue"
q "select state, count(*) from deliveries where state in ('queued','inflight','parked') group by state" \
    | while IFS='|' read -r s n; do printf '  info    %s: %s\n' "$s" "$n"; done
pk=$(q "select count(*) from users where parked = 1")
ok "people parked (waiting until heard): ${pk:-0}"
old=$(q "select count(*) from deliveries where state='inflight' and sent_at < $((now - 600))")
[ "${old:-0}" = 0 ] && ok "nothing stuck in flight" || prob "$old delivery(ies) in flight for over 10 min" "tail logs/listener.log; restart the listener if it's hung"
lx=$(q "select count(*) from lxmf_queue where state in ('new','taken') and created_at < $((now - 600))")
[ "${lx:-0}" = 0 ] && ok "LXMF queue moving" || prob "$lx LXMF row(s) waiting over 10 min" "is robocore-lxmf running? tail logs/lxmf.log"

echo "== Errors (last 24 h)"
since=$(date -d '24 hours ago' '+%F %T')
for f in logs/listener.log logs/lxmf.log; do
    [ -f "$f" ] || continue
    n=$(awk -v s="$since" 'substr($0,1,19) >= s' "$f" | grep -ciE "traceback|error|exception")
    [ "$n" = 0 ] && ok "$f: no errors" || note "$f: $n error line(s)" "grep -iE 'traceback|error' $f | tail"
done

if systemctl cat cloudflared >/dev/null 2>&1 || [ -n "$(q "select value from config where topic='web' and field='tunnel'")" ]; then
echo "== Outside (Cloudflare Tunnel, spec 22.12)"
tun=$(q "select lower(value) from config where topic='web' and field='tunnel'")
outm=$(q "select lower(value) from config where topic='web' and field='outside'")
cf=$(systemctl is-active cloudflared 2>/dev/null)
case "$tun" in yes|on|1|true) tun=yes ;; *) tun=no ;; esac
if [ "$cf" = active ]; then
    ok "cloudflared running (since $(systemctl show -p ActiveEnterTimestamp --value cloudflared | cut -d' ' -f2-3))"
    [ "$tun" = yes ] && ok "[web] tunnel yes: tunnel visitors count as outside" \
        || prob "cloudflared runs but [web] tunnel isn't yes: internet visitors would count as HOME" "./set_config.py web tunnel yes --new  (or sudo systemctl stop cloudflared)"
    ready=""
    for port in 20241 20242 20243 20244 20245; do
        c=$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 "http://127.0.0.1:$port/ready" 2>/dev/null)
        [ "$c" = 200 ] && { ready=$port; break; }
    done
    [ -n "$ready" ] && ok "tunnel connected to Cloudflare (ready on :$ready)" \
        || note "tunnel not reported ready" "journalctl -u cloudflared -n 30; is the internet up?"
    mem=$(ps -C cloudflared -o rss= 2>/dev/null | awk '{s+=$1} END {print int(s/1024)}')
    ok "cloudflared memory ${mem:-?} MB; free for everything: $(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo) MB"
elif systemctl cat cloudflared >/dev/null 2>&1; then
    prob "cloudflared is $cf" "sudo systemctl restart cloudflared; journalctl -u cloudflared -n 30"
else
    ok "cloudflared not installed yet ([web] tunnel $tun)"
fi
printf '  info    [web] outside: %s, admin host: %s\n' "${outm:-off}" "$( [ -n "$(q "select value from config where topic='web' and field='admin_host'")" ] && echo set || echo none)"
fi

echo "== Backups"
b=$(ls -1d backups/*/ 2>/dev/null | tail -1)
if [ -n "$b" ]; then
    age=$(( (now - $(stat -c %Y "$b")) / 3600 ))
    [ "$age" -le 26 ] && ok "newest backup $(basename "$b") (${age} h old)" || prob "newest backup is ${age} h old" "tail logs/backup.log; crontab -l"
else
    prob "no backups in ~/RoboCore/backups" "see docs/new-pi-setup.md (backup cron)"
fi
grep -q "integrity ok" <(tail -12 logs/backup.log 2>/dev/null) && ok "last backup: integrity ok" || note "no 'integrity ok' in the last backup.log lines" "tail logs/backup.log"

echo "== Pi"
t=$(vcgencmd get_throttled 2>/dev/null | cut -d= -f2)
[ "$t" = 0x0 ] && ok "power ok (never throttled)" || note "throttled=$t" "check the power supply"
d=$(df --output=pcent / | tail -1 | tr -dc 0-9)
[ "$d" -lt 80 ] && ok "disk ${d}% used" || prob "disk ${d}% used" "clean old logs/backups"
ok "load $(cut -d' ' -f1 /proc/loadavg), up $(uptime -p | sed 's/up //')"
# clock (backlog B3 F0): group-wide changes are stamped with it; synced over the internet (NTP)
if [ "$(timedatectl show -p NTPSynchronized --value 2>/dev/null)" = yes ]; then
    s=/run/systemd/timesync/synchronized
    [ -e "$s" ] && ok "clock synced $(( ($(date +%s) - $(stat -c %Y "$s")) / 60 )) min ago (NTP)" || ok "clock synced (NTP)"
else
    note "clock NOT synced (NTP)" "needs the internet: ping 1.1.1.1; journalctl -u systemd-timesyncd -n 20"
fi

echo
echo "$bad problem(s), $warn warning(s)"
[ "$bad" = 0 ]
