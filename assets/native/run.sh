#!/bin/sh
# Manual, reversible runtime. Nothing is added to firmware or boot scripts.
set -eu
BASE=/data/opt/alisa-standalone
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

monitor_ready() {
    owned_monitor || return 1
    [ -r "$RUNTIME/monitor.ready" ] || return 1
    [ "$(cat "$RUNTIME/monitor.ready")" = "$task_monitor_pid" ]
}

case "${1:-}" in
    start)
        if monitor_ready; then echo 'Standalone runtime is already started'; exit 0; fi
        if owned_monitor; then
            task_start_pid=$task_monitor_pid
        else
            # Fail before touching the active Quasar profile or creating a PID file.
            if ! command -v setsid >/dev/null 2>&1; then
                echo 'Standalone startup requires setsid; no runtime was started' >&2
                exit 1
            fi
            # Avoid stealing the working PC bridge's Quasar profile.
            if pidof quasar_launcher2 >/dev/null; then
                for task_launcher_pid in $(pidof quasar_launcher2); do
                    task_launcher_command=$(tr '\000' ' ' < "/proc/$task_launcher_pid/cmdline")
                    case "$task_launcher_command" in
                        *'/data/opt/alice-voice/'*) echo 'Stop the PC bridge first' >&2; exit 1 ;;
                    esac
                done
            fi
            # ADB and some Dropbear shells send SIGHUP to their background job
            # when the connection closes. A separate session keeps the runtime
            # alive after the launcher command returns.
            rm -f "$RUNTIME/monitor.ready"
            nohup setsid sh "$BASE/run.sh" monitor >"$RUNTIME/daemon.log" 2>&1 </dev/null &
            task_start_pid=$!
            echo "$task_start_pid" > "$RUNTIME/monitor.pid"
        fi
        # The detached process may fail during exec, profile switching or client
        # startup. Only this monitor's readiness acknowledgement means success.
        task_wait=0
        while [ "$task_wait" -lt 90 ]; do
            if monitor_ready; then echo 'Standalone runtime ready'; exit 0; fi
            if ! kill -0 "$task_start_pid" 2>/dev/null; then
                wait "$task_start_pid" 2>/dev/null || true
                if [ "$(cat "$RUNTIME/monitor.pid" 2>/dev/null || true)" = "$task_start_pid" ]; then
                    rm -f "$RUNTIME/monitor.pid" "$RUNTIME/monitor.ready"
                fi
                echo 'Standalone startup failed; inspect daemon.log' >&2
                exit 1
            fi
            sleep .5; task_wait=$((task_wait + 1))
        done
        if owned_monitor && [ "$task_monitor_pid" = "$task_start_pid" ]; then
            kill -TERM "$task_start_pid" 2>/dev/null || true
        fi
        echo 'Standalone startup timed out; inspect daemon.log' >&2
        exit 1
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
            rm -f "$RUNTIME/monitor.pid" "$RUNTIME/monitor.ready" "$RUNTIME/client.pid"
        }
        trap cleanup EXIT
        trap 'exit 0' HUP INT TERM
        "$BASE/profile.sh" bridge
        (
            if [ -r "$BASE/runtime.env" ]; then . "$BASE/runtime.env"; fi
            if tr '\000' '\n' < /proc/device-tree/compatible | grep -Eq '^amlogic,[[:space:]]*axg$' &&
               grep -Eq '"deviceType"[[:space:]]*:[[:space:]]*"yandexmini"' /system/vendor/quasar/quasar.cfg; then
                export ALISA_MINI1=1
                export ALISA_AGENT_DONOR=/bin/true
                # Explicit Mini 1 workarounds: focus protocol and STUN were not usable.
                export ALISA_DISABLE_NATIVE_FOCUS=1
                export ALISA_DISABLE_STUN=1
                export LD_LIBRARY_PATH="$BASE/volume-libs:/system/vendor/quasar/libs${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
                export ALISA_PCM_DEVICE=plughw:0,0
                export ALISA_VOLUME_FILE=/data/quasar/last_vendor_volume
            fi
            # The factory focus opt-in is separate from generated runtime.env.
            unset ALICE_NATIVE_FACTORY_FOCUS_FALLBACK
            if [ "$(cat "$BASE/factory-focus-fallback" 2>/dev/null)" = 1 ] &&
               [ "$(cat /system/vendor/quasar/version_full 2>/dev/null)" = '0.8.1.3.3142798692.20250611.factory-8' ] &&
               [ -r /proc/device-tree/compatible ] &&
               tr '\000' '\n' < /proc/device-tree/compatible | grep -Fxq 'yandex,bergamot-evt1'; then
                export ALICE_NATIVE_WIRE_FORMAT=fields
                export ALICE_NATIVE_FACTORY_FOCUS_FALLBACK=1
            fi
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
                       grep -Fq 'yandex,station-mini2' /proc/device-tree/compatible ||
                       [ "${ALISA_MINI1:-0}" = 1 ]; } &&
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
            kill -0 "$task_child_pid" 2>/dev/null || exit 1
            if "$BASE/bin/alisa-standalone" status "$BASE/state" 2>/dev/null | grep -q '"agent_connected": true'; then
                "$BASE/profile.sh" commit
                echo "$$" > "$RUNTIME/monitor.ready"
                echo 'Standalone runtime ready'
                wait "$task_child_pid" || true
                exit 0
            fi
            sleep .5; task_wait=$((task_wait + 1))
        done
        echo 'Standalone startup timed out' >&2
        exit 1
        ;;
    stop)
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
    *) echo 'Usage: run.sh start|stop|status' >&2; exit 2 ;;
esac
