# Honeywell T5 Keep-Alive for Home Assistant

A custom integration that keeps a **Honeywell / Resideo T5 (or T6) thermostat
paired through HomeKit** connected to Home Assistant, and brings it back
automatically when it drops off.

It works alongside the built-in **HomeKit Device** (`homekit_controller`)
integration and doesn't replace it. You keep your existing pairing, entities,
automations and history.

## Why the T5 keeps going "unavailable"

The T5's HomeKit server picks a **new TCP port every time it reboots or
rejoins Wi-Fi**. Its IP can also change if the router has no DHCP reservation
for it. Home Assistant learns the new address from the thermostat's mDNS
(Bonjour) announcement. If that announcement is missed (Wi-Fi power save,
multicast filtering on the router or mesh, IGMP snooping, an IoT VLAN), the
HomeKit entry keeps retrying the old address forever:

```
Error while connecting to device ['192.168.1.94']:80: [Errno 111] Connect call failed
```

Once the entry is in that retry state, Home Assistant ignores later mDNS
announcements for it, so it often never recovers on its own.

## What this integration does

Every check interval (60 s by default):

1. **Checks health.** If the HomeKit entry is loaded and its entities are
   available, nothing is done.
2. **Gives it a grace period.** Short drops fix themselves. After the device has
   been unavailable for longer than the grace period (120 s by default), it:
3. **Searches the network for the thermostat**, matching on its HomeKit pairing ID:
   - an active mDNS query and browse for `_hap._tcp`,
   - then a check of your static IP (if set) and the last known IP on the last
     known port,
   - then, if enabled, a TCP **port scan** of that IP. Each open port is checked
     for a real HomeKit server. A scan runs at most once every 30 minutes.
4. **Writes the new IP and port into the HomeKit entry** and reloads it. Reloads
   back off exponentially (1, 2, 4 … up to 30 minutes) so the thermostat isn't
   hammered.
5. After 30 minutes offline it raises a **Repair** with troubleshooting steps.
   The repair clears itself when the thermostat comes back.

### Entities

They appear on a "*Tstat-XXXX Keep-Alive*" device:

| Entity | What it shows |
| --- | --- |
| `binary_sensor.…_connected` | Connectivity; attributes give `unavailable_since` and `last_error` |
| `sensor.…_connection_status` | `connected`, `waiting`, `searching`, `reconnecting`, `not_found`, `missing_entry` |
| `sensor.…_reconnects` | How many times the watchdog has had to step in |
| `sensor.…_last_reconnect` | When it last did |
| `sensor.…_homekit_address` | The IP:port Home Assistant is using |
| `button.…_reconnect_now` | Search and reconnect immediately, skipping the grace period and back-off |

## Install

**HACS (custom repository):** HACS → ⋮ → *Custom repositories* → add this
repository's URL as type *Integration*, install **Honeywell T5 Keep-Alive**,
and restart Home Assistant.

**Manual:** copy `custom_components/t5_keepalive` into your Home Assistant
`config/custom_components/` folder (with the Samba, SSH or Studio Code Server
add-on), then restart.

Then go to **Settings → Devices & services → Add integration → Honeywell T5
Keep-Alive**, pick the thermostat, and accept the defaults.

### Recommended settings

- **Give the thermostat a DHCP reservation** on your router and enter that IP
  in the options. The IP then never changes, and the watchdog can find the
  thermostat even when mDNS isn't getting through.
- **Turn on "Scan for the thermostat's HomeKit port"** if the thermostat still
  goes missing after reboots. Ports that refuse the connection answer
  immediately, so on a LAN a full scan takes a few seconds.

## Requirements

- Home Assistant 2025.1 or newer (tested against 2026.10).
- The T5 already paired with the **HomeKit Device** integration. It has to be
  paired to Home Assistant, not to Apple Home. To move it: remove it from Apple
  Home, then factory reset its HomeKit pairing on the thermostat (Menu → Wi-Fi /
  HomeKit) so Home Assistant can discover it.

## Development

```bash
uv venv -p 3.14 && . .venv/bin/activate
uv pip install pytest-homeassistant-custom-component aiohomekit
pytest
```
