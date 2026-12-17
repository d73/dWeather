"""IPv4 addresses used for trusted local-network access."""

import ipaddress
import socket
import time
from functools import lru_cache

PRIVATE_NETWORKS = tuple(ipaddress.ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def trusted_address(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    return address.version == 4 and (address.is_loopback or any(address in net for net in PRIVATE_NETWORKS))


def lan_addresses() -> list[str]:
    return list(_lan_addresses(int(time.monotonic() // 30)))


@lru_cache(maxsize=2)
def _lan_addresses(_time_bucket: int) -> tuple[str, ...]:
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        return ()
    return tuple(sorted(
        address for address in addresses if isinstance(address, str) and trusted_address(address)
        and not address.startswith("127.")
    ))
