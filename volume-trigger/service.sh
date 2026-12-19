#!/bin/sh
set -eu
app=/data/opt/alisa-volume-trigger/trigger.sh
pidfile=/tmp/alisa-volume-trigger.pid
umask 077

running() {
    [ -s "$pidfile" ] || return 1
    pid=$(cat "$pidfile")
    [ -r "/proc/$pid/cmdline" ] || return 1
    tr '\000' ' ' < "/proc/$pid/cmdline" | grep -Fq "$app run"
}

case "${1:-status}" in
    start)
        running && exit 0
        nohup /bin/sh "$app" run >/tmp/alisa-volume-trigger.log 2>&1 </dev/null &
        echo $! > "$pidfile"
        ;;
    stop)
        if running; then
            kill -TERM "$pid"
        fi
        rm -f "$pidfile"
        ;;
    status)
        running
        ;;
    *) exit 2 ;;
esac
