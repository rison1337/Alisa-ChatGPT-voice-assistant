#!/bin/sh
set -eu
BASE=/data/opt/alisa-standalone
RUNTIME=/tmp/alisa-standalone
Q=/system/vendor/quasar
PROC=/proc
STOCK=$Q/launch.json
BRIDGE=$BASE/launch.bridge.json
umask 077
mkdir -p "$RUNTIME"

lite1_startup_check() {
    [ "$(cat "$Q/version_full" 2>/dev/null)" = '0.369.1.46.4778262442.20261013.297' ] &&
        tr '\000' '\n' < "$PROC/device-tree/compatible" | grep -Fxq 'yandex,station-micro'
}

process_arg() {
    tr '\000' '\n' 2>/dev/null < "$PROC/$1/cmdline" | sed -n '2p'
}

known_launcher() {
    [ "$(readlink "$PROC/$1/exe" 2>/dev/null)" = "$Q/quasar_launcher2" ] || return 1
    case "$(process_arg "$1")" in "$STOCK"|"$BRIDGE") return 0;; *) return 1;; esac
}

known_worker() {
    case "$(readlink "$PROC/$1/exe" 2>/dev/null)" in
        "$Q/maind")
            case "$(process_arg "$1")" in
                --platformd|--mediad|--telemetry|--fluent-bitd|--updatesd) return 0;;
            esac;;
        "$Q/begemot") return 0;;
    esac
    return 1
}

worker_pids() {
    for worker in $(pidof maind begemot 2>/dev/null || true); do
        if known_worker "$worker"; then printf '%s\n' "$worker"; fi
    done
}

wait_without_launchers() {
    for attempt in 1 2 3 4 5 6 7 8 9 10; do
        if ! pidof quasar_launcher2 >/dev/null 2>&1; then return 0; fi
        sleep .5
    done
    ! pidof quasar_launcher2 >/dev/null 2>&1
}

process_start() {
    sed 's/^.*) //' "$PROC/$1/stat" 2>/dev/null | awk '{print $20}'
}

stop_lite1_stack() {
    launchers=$(pidof quasar_launcher2 2>/dev/null || true)
    for launcher in $launchers; do
        known_launcher "$launcher" || { echo 'Unrecognized Quasar launcher; profile switch refused' >&2; return 1; }
    done
    for launcher in $launchers; do
        birth=$(process_start "$launcher")
        if [ -n "$birth" ] && known_launcher "$launcher" && [ "$birth" = "$(process_start "$launcher")" ]; then
            kill -TERM "$launcher" 2>/dev/null || true
        fi
    done
    wait_without_launchers || { echo 'Quasar launcher did not exit' >&2; return 1; }
    for worker in $(worker_pids); do
        birth=$(process_start "$worker")
        # A live launcher or another supervisor still owns a non-orphan worker.
        if [ -n "$birth" ] && ! pidof quasar_launcher2 >/dev/null 2>&1 &&
            grep -Eq '^PPid:[[:space:]]+1$' "$PROC/$worker/status" 2>/dev/null &&
            known_worker "$worker" &&
            [ "$birth" = "$(process_start "$worker")" ]; then
            kill -KILL "$worker" 2>/dev/null || true
        fi
    done
    remaining=25
    while [ "$remaining" -gt 0 ]; do
        if ! pidof quasar_launcher2 >/dev/null 2>&1 && [ -z "$(worker_pids)" ]; then return 0; fi
        sleep .2
        remaining=$((remaining - 1))
    done
    echo 'Quasar workers did not exit; overlapping launch refused' >&2
    return 1
}

audio_worker() {
    for worker in $(worker_pids); do
        [ "$(process_arg "$worker")" = "$2" ] || continue
        awk -v parent="$1" '/^PPid:/{p=$2} /^State:/{s=$2} END{exit !(p==parent && s && s!~/^[TZt]$/)}' \
            "$PROC/$worker/status" 2>/dev/null || continue
        printf '%s\n' "$worker"
    done
}

profile_ready() {
    set -- "$1" $(pidof quasar_launcher2 2>/dev/null || true)
    [ "$#" -eq 2 ] && known_launcher "$2" && [ "$(process_arg "$2")" = "$1" ] || return 1
    platform=$(audio_worker "$2" --platformd)
    media=$(audio_worker "$2" --mediad)
    case "$platform" in ''|*[!0-9]*) return 1;; esac
    case "$media" in ''|*[!0-9]*) return 1;; esac
    for inode in $(awk '$2 == "0100007F:2693" && $4 == "0A" {print $10}' "$PROC/net/tcp"); do
        if ls -l "$PROC/$platform/fd" 2>/dev/null | grep -Fq "socket:[$inode]"; then
            if [ "$1" = "$BRIDGE" ]; then
                grep -Fq "$BASE/vqe_tap.so" "$PROC/$platform/maps" 2>/dev/null || return 1
                grep -Fq "$BASE/tts_gate.so" "$PROC/$media/maps" 2>/dev/null || return 1
            fi
            return 0
        fi
    done
    return 1
}

wait_ready() {
    ready_left=$2
    while [ "$ready_left" -gt 0 ]; do
        if profile_ready "$1"; then return 0; fi
        sleep .5
        ready_left=$((ready_left - 1))
    done
    echo 'Quasar audio services did not become ready' >&2
    return 1
}

restore_stock() {
    if [ "$lite1_checked" = 1 ]; then
        if ! profile_ready "$STOCK"; then
            stop_lite1_stack || return 1
            cleanup_receivers
            unset ALSA_CONFIG_PATH
            "$Q/q" start 7>&- || return 1
            wait_ready "$STOCK" 40 || return 1
        fi
        cancel_guard
    else
        cancel_guard
        cleanup_receivers
        unset ALSA_CONFIG_PATH
        "$Q/q" restart
    fi
}

cleanup_receivers() {
    # A remote command without a PTY may survive a dropped SSH connection.
    # Match only this prototype's receiver and its earlier capture probes.
    for task_audio_pid in $(pidof arecord socat aplay true 2>/dev/null || true); do
        [ -r "/proc/$task_audio_pid/cmdline" ] || continue
        task_audio_command=$(tr '\000' ' ' < "/proc/$task_audio_pid/cmdline")
        case "$task_audio_command" in
            *"$RUNTIME/microphone.sock"*|*"$BASE/native_agent.so"*)
                kill -KILL "$task_audio_pid" 2>/dev/null || true
                ;;
        esac
    done
    rm -f "$BASE/microphone.sock" "$BASE/native-muted" "$BASE/tts.lease" "$BASE/tts.lease.new" "$BASE/tts-gate.status"
    rm -f "$RUNTIME/microphone.sock" "$RUNTIME/tts.lease" "$RUNTIME/tts.lease.new" "$RUNTIME/tts-gate.status"
}

cancel_guard() {
    rm -f "$RUNTIME/rollback.pending"
    if [ -s "$RUNTIME/rollback.pid" ]; then
        task_guard_pid=$(cat "$RUNTIME/rollback.pid")
        if [ "$task_guard_pid" != "$$" ] && [ -r "/proc/$task_guard_pid/cmdline" ]; then
            task_guard_command=$(tr '\000' ' ' < "/proc/$task_guard_pid/cmdline")
            case "$task_guard_command" in
                *rollback.pending*|*profile.sh\ guard*) kill "$task_guard_pid" 2>/dev/null || true ;;
            esac
        fi
        rm -f "$RUNTIME/rollback.pid"
    fi
}

lite1_checked=0
if lite1_startup_check; then lite1_checked=1; fi
if [ "${1:-}" = wait-stock ]; then
    [ "$lite1_checked" = 0 ] || wait_ready "$STOCK" 120
    exit $?
fi
if [ "${1:-}" = guard ]; then sleep 180; fi
# Child launchers and the guard timer must not inherit the profile lock.
if [ "$lite1_checked" = 1 ]; then
    exec 7>"$RUNTIME/profile.lock"
    flock -x 7
fi

case "${1:-}" in
    guard)
        if [ -f "$RUNTIME/rollback.pending" ] && [ "$(cat "$RUNTIME/rollback.pid" 2>/dev/null)" = "$$" ]; then
            restore_stock
        fi
        ;;
    bridge)
        cancel_guard
        cleanup_receivers
        touch "$RUNTIME/rollback.pending"
        nohup "$BASE/profile.sh" guard 7>&- >"$RUNTIME/rollback.log" 2>&1 </dev/null &
        echo $! >"$RUNTIME/rollback.pid"
        if [ "$lite1_checked" = 1 ]; then
            stop_lite1_stack
        else
            # The stock stop command exits nonzero when an optional process is absent.
            "$Q/q" stop || true
            if pidof quasar_launcher2 >/dev/null; then
                echo 'The stock launcher is still running' >&2
                exit 1
            fi
        fi
        cd /data/quasar
        export CA_CERTIFICATES="$Q/ca-certificates.crt"
        export LD_LIBRARY_PATH="$Q/libs"
        ulimit -n 10240
        ulimit -s 1024
        nohup "$Q/quasar_launcher2" "$BRIDGE" 7>&- >/dev/null 2>&1 </dev/null &
        if [ "$lite1_checked" = 1 ]; then wait_ready "$BRIDGE" 30; else sleep 1; fi
        ;;
    commit)
        [ "$lite1_checked" = 0 ] || profile_ready "$BRIDGE" || exit 1
        cancel_guard
        ;;
    stock)
        restore_stock
        ;;
    *)
        echo 'Usage: profile.sh bridge|commit|stock' >&2
        exit 2
        ;;
esac
