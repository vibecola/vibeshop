"""IP клиента для колонок `inet` (журналы согласий)."""

import ipaddress


def inet_or_none(ip: str | None) -> str | None:
    """Адрес, который примет `inet`, или None: тестовый клиент присылает «testclient»."""
    if not ip:
        return None
    try:
        return str(ipaddress.ip_address(ip))
    except ValueError:
        return None
