"""Find the T5 on the local network when Home Assistant has lost track of it.

The T5's HomeKit server listens on a port that changes every time the
thermostat reboots or rejoins Wi-Fi, and its IP can change too if there is no
DHCP reservation. Home Assistant normally learns the new address from the
thermostat's mDNS announcement. When that announcement is missed (Wi-Fi power
save, multicast filtering on the router or mesh, a VLAN boundary), the HomeKit
entry keeps retrying a dead address forever.

This module looks for the thermostat in three ways:

1. An active mDNS browse for ``_hap._tcp``, matched on the pairing id.
2. A check of a known host (static or last known) on its last known port.
3. Optionally, a TCP port scan of that host, where each open port is checked
   for a HomeKit (HAP) server.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import time
from dataclasses import dataclass, field

from homeassistant.components import zeroconf as ha_zeroconf
from homeassistant.core import HomeAssistant
from zeroconf import ServiceStateChange, Zeroconf
from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo

from .const import HAP_TYPE

_LOGGER = logging.getLogger(__name__)

MDNS_BROWSE_SECONDS = 6
MDNS_RESOLVE_MS = 3000
HAP_PROBE_TIMEOUT = 3.0
SCAN_CONNECT_TIMEOUT = 0.6
SCAN_CONCURRENCY = 96


@dataclass
class FoundAddress:
    """A network address where the thermostat answered."""

    host: str
    port: int
    hosts: list[str] = field(default_factory=list)
    source: str = ""

    def as_entry_data(self) -> dict:
        """Return the homekit_controller config entry fields for this address."""
        hosts = self.hosts or [self.host]
        return {
            "AccessoryIP": self.host,
            "AccessoryIPs": hosts,
            "AccessoryPort": self.port,
        }


def normalize_id(value: str | bytes | None) -> str:
    """Normalize a HomeKit device id for comparison."""
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.decode(errors="ignore")
    return value.strip().lower()


def _usable_ip(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    return not (ip.is_link_local or ip.is_unspecified or ip.is_loopback)


async def async_find_via_mdns(
    hass: HomeAssistant, pairing_id: str, name_hint: str | None = None
) -> FoundAddress | None:
    """Actively browse mDNS for the accessory with the given pairing id."""
    aiozc = await ha_zeroconf.async_get_async_instance(hass)
    zc: Zeroconf = aiozc.zeroconf
    wanted = normalize_id(pairing_id)

    candidates: list[str] = []
    if name_hint:
        candidates.append(f"{name_hint}.{HAP_TYPE}")

    seen: set[str] = set(candidates)

    def _on_change(
        zeroconf: Zeroconf,
        service_type: str,
        name: str,
        state_change: ServiceStateChange,
    ) -> None:
        if state_change is not ServiceStateChange.Removed and name not in seen:
            seen.add(name)
            candidates.append(name)

    # Look up the expected name first; that is quick when it answers.
    if name_hint:
        found = await _async_resolve(zc, candidates[0], wanted)
        if found:
            return found

    browser = AsyncServiceBrowser(zc, HAP_TYPE, handlers=[_on_change])
    try:
        await asyncio.sleep(MDNS_BROWSE_SECONDS)
    finally:
        await browser.async_cancel()

    for name in candidates:
        found = await _async_resolve(zc, name, wanted)
        if found:
            return found
    _LOGGER.debug(
        "mDNS browse saw %d HomeKit services, none matched %s",
        len(candidates),
        pairing_id,
    )
    return None


async def _async_resolve(zc: Zeroconf, name: str, wanted: str) -> FoundAddress | None:
    info = AsyncServiceInfo(HAP_TYPE, name)
    try:
        if not await info.async_request(zc, MDNS_RESOLVE_MS):
            return None
    except Exception:  # noqa: BLE001 - zeroconf raises a variety of errors
        _LOGGER.debug("Failed resolving %s", name, exc_info=True)
        return None

    props = {
        normalize_id(k): v for k, v in (info.properties or {}).items() if k is not None
    }
    if normalize_id(props.get("id")) != wanted:
        return None

    hosts = [a for a in info.parsed_scoped_addresses() if _usable_ip(a)]
    if not hosts or not info.port:
        return None
    # Prefer IPv4: that is what the T5 has been seen to answer on reliably.
    hosts.sort(key=lambda a: ":" in a)
    return FoundAddress(host=hosts[0], port=info.port, hosts=hosts, source="mdns")


async def async_tcp_open(host: str, port: int, timeout: float) -> bool:
    """Return True if a TCP connection to host:port succeeds."""
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except (OSError, TimeoutError):
        return False
    writer.close()
    try:
        await writer.wait_closed()
    except OSError:
        pass
    return True


async def async_is_hap_server(host: str, port: int) -> bool:
    """Return True if host:port looks like a HomeKit accessory server.

    An unauthenticated GET /accessories on a HAP server is answered with
    ``470 Connection Authorization Required`` (or a hap+json body). Nothing
    else on a home network answers like that.
    """
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port), HAP_PROBE_TIMEOUT
        )
    except (OSError, TimeoutError):
        return False
    try:
        writer.write(
            f"GET /accessories HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode()
        )
        await writer.drain()
        data = await asyncio.wait_for(reader.read(1024), HAP_PROBE_TIMEOUT)
    except (OSError, TimeoutError):
        return False
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass

    head = data[:200].lower()
    return b" 470" in head or b"hap+json" in data.lower() or b"-70401" in data


async def async_find_on_host(
    host: str, known_port: int | None, port_scan: bool
) -> FoundAddress | None:
    """Look for the HAP server on one host: the known port first, then a scan."""
    if known_port and await async_is_hap_server(host, known_port):
        return FoundAddress(host=host, port=known_port, source="known_port")
    if not port_scan:
        return None
    _LOGGER.info("Scanning %s for the thermostat's HomeKit port", host)
    port = await _async_scan_host(host)
    if port is None:
        return None
    return FoundAddress(host=host, port=port, source="port_scan")


async def _async_scan_host(host: str) -> int | None:
    """Scan every TCP port on host and return the first one that speaks HAP."""
    # Ephemeral ports first: the T5's HAP server is normally up there.
    ports = iter([*range(49152, 65536), *range(1, 49152)])
    result: list[int] = []
    open_ports: list[int] = []

    async def _worker() -> None:
        for port in ports:
            if result:
                return
            if not await async_tcp_open(host, port, SCAN_CONNECT_TIMEOUT):
                continue
            if await async_is_hap_server(host, port):
                result.append(port)
                return
            open_ports.append(port)

    started = time.monotonic()
    await asyncio.gather(*(_worker() for _ in range(SCAN_CONCURRENCY)))
    _LOGGER.info(
        "Port scan of %s took %.0fs: HomeKit port %s; other open ports %s",
        host,
        time.monotonic() - started,
        result[0] if result else "not found",
        sorted(open_ports) or "none",
    )
    return result[0] if result else None
