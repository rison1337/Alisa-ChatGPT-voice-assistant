#!/bin/sh
# Reversible native runtime and recovery for stations with autostart enabled.
set -eu
BASE=/data/opt/alisa-standalone
TOOLS=/data/opt/alisa-cli
RUNTIME=/tmp/alisa-standalone
umask 077
mkdir -p "$RUNTIME"

owned_monitor() {
    [ -r "$RUNTIME/monitor.pid" ] || return 1
    task_monitor_pid=$(cat "$RUNTIME/monitor.pid")
    case "$task_monitor_pid" in ''|*[!0-9]*) return 1 ;; esac
    [ -r "/proc/$task_monitor_pid/cmdline" ] || return 1
    task_monitor_command=$(tr '\000' ' ' < "/proc/$task_monitor_pid/cmdline")
    case "$task_monitor_command" in *"$BASE/run.sh monitor"*) return 0 ;; *) return 1 ;; esac
}

runtime_lock() {
    # Older firmware can still use the manual launcher without flock.
    if command -v flock >/dev/null; then
        exec 9>"$RUNTIME/lifecycle.lock"
        flock 9
    fi
}

log_event() {
    logger -t alisa-native "$*" 2>/dev/null || true
}

start_monitor() {
    if owned_monitor; then echo 'Standalone runtime is already started'; return 0; fi
    # Avoid stealing the working PC bridge's Quasar profile.
    for task_launcher_pid in $(pidof quasar_launcher2 || true); do
        task_launcher_command=$(tr '\000' ' ' < "/proc/$task_launcher_pid/cmdline") || continue
        case "$task_launcher_command" in
            *'/data/opt/alice-voice/'*) echo 'Stop the PC bridge first' >&2; return 1 ;;
        esac
    done
    # The child retains the lifecycle lock until it has registered its PID.
    nohup sh "$BASE/run.sh" monitor >"$RUNTIME/daemon.log" 2>&1 </dev/null &
    echo 'Standalone runtime is starting'
}

start_watchdog() {
    if [ -f "$TOOLS/native-autostart" ] && command -v flock >/dev/null; then
        nohup sh "$BASE/run.sh" watch >/dev/null 2>&1 </dev/null 9>&- &
    fi
}

vpn_environment_ready() (
    [ -r "$BASE/runtime.env" ] || exit 1
    . "$BASE/runtime.env"
    [ "${ALISA_VPN_REQUIRED:-0}" = 1 ] &&
        [ "${ALISA_PROXY_URL:-}" = socks5h://127.0.0.1:18081 ] &&
        [ "${ALISA_ICE_BIND_ADDRESS:-}" = 172.31.254.1 ] &&
        [ "${LD_PRELOAD:-}" = "$TOOLS/mark.so" ] && [ -r "$TOOLS/mark.so" ]
)

case "${1:-}" in
    start)
        runtime_lock
        start_watchdog
        rm -f "$RUNTIME/recovery-paused"
        start_monitor
        ;;
    watch-start)
        start_watchdog
        ;;
    watch)
        exec 8>"$RUNTIME/watchdog.lock"
        flock -n 8 || exit 0
        while [ -f "$TOOLS/native-autostart" ] && [ -x "$BASE/run.sh" ]; do
            sleep 60
            sh "$BASE/run.sh" recover 8>&- >/dev/null 2>&1 || true
        done
        ;;
    recover)
        command -v flock >/dev/null || exit 0
        runtime_lock
        [ -f "$TOOLS/native-autostart" ] &&
            [ ! -e "$RUNTIME/recovery-paused" ] && [ ! -e "$RUNTIME/update-paused" ] || exit 0
        owned_monitor && exit 0
        # If the monitor was killed but the daemon survived, leave it running.
        if "$BASE/bin/alisa-standalone" status "$BASE/state" 2>/dev/null |
            grep -q '"agent_connected": true'; then
            exit 0
        fi
        if [ -f "$TOOLS/vpn-required" ] ||
           grep -qx 'export ALISA_VPN_REQUIRED=1' "$BASE/runtime.env" 2>/dev/null; then
            if ! vpn_environment_ready ||
               ! "$TOOLS/vpn.sh" ready >/dev/null 2>&1; then
                log_event 'watchdog waiting for required VPN'
                exit 0
            fi
        fi
        log_event 'watchdog attempting to start stopped GPT client'
        start_monitor
        ;;
    monitor)
        task_child_pid=''
        cleanup() {
            # A caught signal resets in executed programs; an ignored signal
            # would leak into the restored launcher and prevent its next stop.
            trap ':' HUP INT TERM
            if [ -n "$task_child_pid" ] && [ -r "/proc/$task_child_pid/cmdline" ]; then
                task_child_command=$(tr '\000' ' ' < "/proc/$task_child_pid/cmdline")
                case "$task_child_command" in
                    *"$BASE/bin/alisa-standalone serve $BASE/state"*)
                        kill -TERM "$task_child_pid" 2>/dev/null || true
                        task_wait=0
                        while kill -0 "$task_child_pid" 2>/dev/null && [ "$task_wait" -lt 30 ]; do
                            sleep .2; task_wait=$((task_wait + 1))
                        done
                        kill -KILL "$task_child_pid" 2>/dev/null || true
                        wait "$task_child_pid" 2>/dev/null || true
                        ;;
                esac
            fi
            "$BASE/profile.sh" stock || true
            rm -f "$RUNTIME/monitor.pid" "$RUNTIME/client.pid"
        }
        trap cleanup EXIT
        trap '[ -e "$RUNTIME/recovery-paused" ] || log_event "launcher interrupted by signal"; exit 0' HUP INT TERM
        printf '%s\n' "$$" > "$RUNTIME/monitor.pid"
        exec 9>&-
        "$BASE/profile.sh" bridge
        (
            if [ -r "$BASE/runtime.env" ]; then . "$BASE/runtime.env"; fi
            # If IPv4 is available, avoid dual-stack STUN delays. Bind the
            # IPv4 wildcard, not today's interface address: each new ICE agent
            # then gathers current interfaces after Wi-Fi/DHCP changes. Keep
            # explicit VPN bindings and the IPv6-only fallback unchanged.
            if [ -z "${ALISA_ICE_BIND_ADDRESS:-}" ]; then
                task_ice_address=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for (i=1;i<NF;i++) if ($i=="src") {print $(i+1);exit}}') || task_ice_address=''
                case "$task_ice_address" in
                    ''|*[!0-9.]*) ;;
                    *) export ALISA_ICE_BIND_ADDRESS=0.0.0.0 ;;
                esac
            fi
            # Stations whose debugfs listing lacks the client's "|mute-switch "
            # line would otherwise silence the microphone. Lite 1 has no switch
            # at all and gets a static always-on listing; Mini 2 has a momentary
            # button handled by maind before VQE and gets the same listing.
            # Yandex Station 2 (yandexmidi) labels it MUTE_SWITCH/MUTE_STATE
            # with active-low polarity; mute_gpio.so converts that listing on
            # each read so the physical mute switch keeps working.
            if [ -r "$BASE/mute_gpio.so" ]; then
                if tr '\000' '\n' < /proc/device-tree/compatible | grep -Eq '^(yandex,station-midi|yandexmidi|station-midi)$'; then
                    export LD_PRELOAD="${LD_PRELOAD:+$LD_PRELOAD }$BASE/mute_gpio.so"
                elif { grep -Fq 'yandex,station-micro' /proc/device-tree/compatible ||
                       grep -Fq 'yandex,station-mini2' /proc/device-tree/compatible; } &&
                     ! grep -q '|mute-switch ' /sys/kernel/debug/gpio 2>/dev/null; then
                    printf ' gpio-0 (                    |mute-switch         ) in  hi\n' > "$RUNTIME/mute-gpio"
                    export ALICE_MUTE_GPIO_FILE="$RUNTIME/mute-gpio"
                    export LD_PRELOAD="${LD_PRELOAD:+$LD_PRELOAD }$BASE/mute_gpio.so"
                fi
            fi
            exec "$BASE/bin/alisa-standalone" serve "$BASE/state"
        ) &
        task_child_pid=$!
        echo "$task_child_pid" > "$RUNTIME/client.pid"
        task_wait=0
        while [ "$task_wait" -lt 40 ]; do
            if ! kill -0 "$task_child_pid" 2>/dev/null; then
                task_exit=0
                wait "$task_child_pid" || task_exit=$?
                log_event "GPT client exited during startup (status $task_exit)"
                exit 1
            fi
            if "$BASE/bin/alisa-standalone" status "$BASE/state" 2>/dev/null | grep -q '"agent_connected": true'; then
                "$BASE/profile.sh" commit
                echo 'Standalone runtime ready'
                task_exit=0
                wait "$task_child_pid" || task_exit=$?
                log_event "GPT client exited (status $task_exit)"
                exit 0
            fi
            sleep .5; task_wait=$((task_wait + 1))
        done
        echo 'Standalone startup timed out' >&2
        log_event 'GPT client startup timed out'
        exit 1
        ;;
    stop)
        runtime_lock
        if [ "${2:-}" = --update ]; then
            : > "$RUNTIME/update-paused"
        else
            : > "$RUNTIME/recovery-paused"
        fi
        if owned_monitor; then
            kill -TERM "$task_monitor_pid"
            task_wait=0
            while owned_monitor && [ "$task_wait" -lt 100 ]; do sleep .2; task_wait=$((task_wait + 1)); done
            if owned_monitor; then echo 'Runtime is still stopping' >&2; exit 1; fi
        fi
        echo 'Standalone runtime stopped'
        ;;
    status)
        exec "$BASE/bin/alisa-standalone" status "$BASE/state"
        ;;
    *) echo 'Usage: run.sh start|stop|status|watch-start' >&2; exit 2 ;;
esac
