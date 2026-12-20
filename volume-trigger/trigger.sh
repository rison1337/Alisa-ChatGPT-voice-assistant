#!/bin/sh
# Обходной триггер голосовых команд: ждёт две заданные последовательности
# громкости, опрашивая Master через amixer. Звук не читает и не записывает.
set -eu

voice_client=${VOICE_CLIENT:-/data/opt/alisa-standalone/bin/alisa-standalone}
voice_state=${VOICE_STATE:-/data/opt/alisa-standalone/state}
poll_delay=${POLL_DELAY:-.12}
uptime_file=${UPTIME_FILE:-/proc/uptime}
pattern=
started=0

observe_volume() {
    value=$1
    now=$2
    if [ $((now - started)) -gt 12 ]; then
        pattern=
    fi
    case "$pattern:$value" in
        *:10)
            pattern=10
            started=$now
            ;;
        10:40|10:20)
            pattern="$pattern,$value"
            ;;
        10,40:20)
            pattern=
            action=open
            ;;
        10,20:40)
            pattern=
            action=close
            ;;
        *)
            pattern=
            ;;
    esac
}

read_volume() {
    amixer get Master 2>/dev/null | awk '/Mono: Playback/ {value=$4; gsub(/[^0-9]/,"",value); print value; exit}'
}

handle_action() {
    if [ "$action" = close ]; then
        native_action=close
    else
        native_action=open
    fi
    if "$voice_client" "$native_action" "$voice_state" >/dev/null 2>&1; then
        printf '%s chat %s\n' "$(date +%FT%T)" "$native_action"
    else
        printf '%s chat %s failed\n' "$(date +%FT%T)" "$native_action" >&2
    fi
}

run_trigger() {
    previous=$(read_volume)
    stable=$previous
    observations=0
    while :; do
        sleep "$poll_delay"
        value=$(read_volume)
        [ -n "$value" ] || continue
        if [ "$value" = "$previous" ]; then
            [ "$observations" -ge 2 ] || observations=$((observations + 1))
        else
            previous=$value
            observations=1
        fi
        if [ "$observations" -lt 2 ] || [ "$value" = "$stable" ]; then
            continue
        fi
        stable=$value
        action=
        read -r uptime _ < "$uptime_file"
        observe_volume "$value" "${uptime%.*}"
        if [ -n "$action" ]; then
            handle_action
        fi
    done
}

if [ "${1:-}" = run ]; then
    run_trigger
fi
