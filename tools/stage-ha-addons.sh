#!/bin/sh
# Overlay the two already-installed HA local add-ons without changing their data or launchers.
set -eu

src=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
root=${1:-/local_apps}
if [ "$#" -eq 0 ] && [ ! -d "$root/tuya_beacon_p2_lamps" ]; then
    root=/addons
fi
bridge=$root/tuya_beacon_p2_lamps
mqtt=$root/tuya_beacon_p2_mqtt
for file in "$bridge/app/tuya_beacon_bridge/bridge.py" "$mqtt/beacon_mqtt.py" "$bridge/config.yaml" "$mqtt/config.yaml"; do
    [ -f "$file" ] || { echo "Missing installed add-on file: $file" >&2; exit 1; }
done
for addon in "$bridge" "$mqtt"; do
    grep -Eq "^slug: [\"']?$(basename "$addon")[\"']?[[:space:]]*$" "$addon/config.yaml" || { echo "Unexpected slug in $addon" >&2; exit 1; }
done
# Generate both manifests before replacing anything. Re-running is safe.
stage=$(mktemp -d)
trap 'rm -f "$stage/bridge.yaml" "$stage/mqtt.yaml"; rmdir "$stage"' EXIT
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
awk '/^version:/ {print "version: \"1.1.0\""; n++; next} {print} END {if(n != 1) exit 1}' "$mqtt/config.yaml" > "$stage/mqtt.yaml"

install_file() {
    cp "$1" "$2.new"
    mv -f "$2.new" "$2"
}
install_file "$src/bridge-patch/bridge.py" "$bridge/app/tuya_beacon_bridge/bridge.py"
install_file "$src/mqtt/beacon_mqtt.py" "$mqtt/beacon_mqtt.py"
install_file "$stage/bridge.yaml" "$bridge/config.yaml"
install_file "$stage/mqtt.yaml" "$mqtt/config.yaml"
echo "Staged bridge 0.3.3 and MQTT 1.1.0. Reload the add-on store and update both installed add-ons."
