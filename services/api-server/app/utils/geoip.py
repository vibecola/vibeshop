import httpx


async def get_city_by_ip(ip: str) -> str | None:
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(
                f"http://ip-api.com/json/{ip}?lang=ru"
            )
            response.raise_for_status()
            data = response.json()
            return data.get("city")
    except Exception:
        return None