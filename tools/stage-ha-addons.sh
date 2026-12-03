#!/bin/sh
# Overlay the two already-installed HA local add-ons without changing their data or launchers.
set -eu

src=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
mqtt_only=false
if [ "${1:-}" = "--mqtt-only" ]; then
    mqtt_only=true
    shift
fi
root=${1:-/local_apps}
if [ "$#" -eq 0 ] && [ ! -d "$root/tuya_beacon_p2_lamps" ]; then
    root=/addons
fi
bridge=$root/tuya_beacon_p2_lamps
mqtt=$root/tuya_beacon_p2_mqtt
check_addon() {
    addon=$1
    grep -Eq "^slug: [\"']?$(basename "$addon")[\"']?[[:space:]]*$" "$addon/config.yaml" || { echo "Unexpected slug in $addon" >&2; exit 1; }
    [ -f "$2" ] || { echo "Missing installed add-on file: $2" >&2; exit 1; }
}
check_addon "$mqtt" "$mqtt/beacon_mqtt.py"
# Generate both manifests before replacing anything. Re-running is safe.
stage=$(mktemp -d)
trap 'rm -f "$stage/bridge.yaml" "$stage/mqtt.yaml"; rmdir "$stage"' EXIT
if [ "$mqtt_only" = false ]; then
    check_addon "$bridge" "$bridge/app/tuya_beacon_bridge/bridge.py"
    awk '
    /^version:/ {print "version: \"0.3.3\""; versions++; next}
    /^  repeat_count:/ {next}
    {print}
    /^  transmit_seconds:/ {
        if ($0 ~ /float\(/) {print "  repeat_count: int(1,5)"; schemas++}
        else {print "  repeat_count: 2"; defaults++}
    }
    END {if (versions != 1 || schemas != 1 || defaults != 1) exit 1}
' "$bridge/config.yaml" > "$stage/bridge.yaml"
fi
awk '/^version:/ {print "version: \"1.2.0\""; n++; next} {print} END {if(n != 1) exit 1}' "$mqtt/config.yaml" > "$stage/mqtt.yaml"

install_file() {
    cp "$1" "$2.new"
    mv -f "$2.new" "$2"
}
if [ "$mqtt_only" = false ]; then
    install_file "$src/bridge-patch/bridge.py" "$bridge/app/tuya_beacon_bridge/bridge.py"
    install_file "$stage/bridge.yaml" "$bridge/config.yaml"
fi
install_file "$src/mqtt/beacon_mqtt.py" "$mqtt/beacon_mqtt.py"
install_file "$stage/mqtt.yaml" "$mqtt/config.yaml"
echo "Staged MQTT 1.2.0. Reload the add-on store and apply available updates."
