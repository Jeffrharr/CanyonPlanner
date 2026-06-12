from __future__ import annotations

import json

import httpx
from bs4 import BeautifulSoup
from ddgs import DDGS


def web_search(query: str, max_results: int = 5) -> str:
    try:
        results = list(DDGS().text(query, max_results=max_results))
        normalized = [
            {"title": r["title"], "url": r["href"], "snippet": r["body"]}
            for r in results
        ]
        return json.dumps(normalized, indent=2)
    except Exception as e:
        return json.dumps([{"error": str(e)}])


def web_fetch(url: str, max_chars: int = 8000) -> str:
    try:
        headers = {"User-Agent": "Mozilla/5.0 (compatible; CanyonPlanner/1.0)"}
        response = httpx.get(url, headers=headers, timeout=15, follow_redirects=True)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header"]):
            tag.decompose()
        text = soup.get_text(separator="\n", strip=True)
        lines = [line.strip() for line in text.split("\n") if line.strip()]
        return "\n".join(lines)[:max_chars]
    except Exception as e:
        return f"Error fetching {url}: {e}"


def geocode(location: str) -> tuple[float, float] | None:
    try:
        response = httpx.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": location, "format": "json", "limit": 1},
            headers={"User-Agent": "CanyonPlanner/1.0"},
            timeout=10,
        )
        data = response.json()
        if data:
            return float(data[0]["lat"]), float(data[0]["lon"])
    except Exception:
        pass
    return None


def get_drive_time_hours(
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
) -> float | None:
    # OSRM takes coordinates as lon,lat
    try:
        url = (
            f"http://router.project-osrm.org/route/v1/driving/"
            f"{origin_lon},{origin_lat};{dest_lon},{dest_lat}"
        )
        response = httpx.get(url, params={"overview": "false"}, timeout=15)
        data = response.json()
        if data.get("code") == "Ok":
            return round(data["routes"][0]["duration"] / 3600, 1)
    except Exception:
        pass
    return None


def get_conditions(canyon_name: str, cached_specs: dict) -> str:
    """Fetch live trip-report pages from Road Trip Ryan and Ropewiki for a named canyon.

    Looks up rtr_url and ropewiki_url from the spec cache, fetches both pages in sequence,
    and returns their raw text content prefixed with source headers. The agent parses the
    returned text for dates, conditions summaries, and individual trip reports.

    Returns a message suggesting web_search if neither URL is known — the agent can then
    search for the RTR page and call web_fetch manually.
    """
    spec = cached_specs.get(canyon_name, {})
    rtr_url: str | None = spec.get("rtr_url")
    ropewiki_url: str | None = spec.get("ropewiki_url")

    if not rtr_url and not ropewiki_url:
        return json.dumps({
            "status": "no_urls",
            "message": (
                f"No RTR or Ropewiki URLs cached for {canyon_name!r}. "
                f"Search '[canyon name] site:roadtripwithryan.com' then web_fetch the result."
            ),
        })

    parts: list[str] = []
    if rtr_url:
        content = web_fetch(rtr_url, max_chars=6000)
        parts.append(f"=== Road Trip Ryan ({rtr_url}) ===\n{content}")
    if ropewiki_url:
        content = web_fetch(ropewiki_url, max_chars=6000)
        parts.append(f"=== Ropewiki ({ropewiki_url}) ===\n{content}")

    return "\n\n".join(parts)


def get_nws_flash_flood_alerts(state: str = "UT") -> dict:
    try:
        response = httpx.get(
            "https://api.weather.gov/alerts/active",
            params={"area": state},
            headers={"User-Agent": "CanyonPlanner/1.0"},
            timeout=10,
        )
        data = response.json()
        alerts = []
        for feature in data.get("features", []):
            props = feature["properties"]
            event = props.get("event", "")
            if "flood" in event.lower():
                alerts.append({
                    "event": event,
                    "headline": props.get("headline", ""),
                    "description": props.get("description", "")[:400],
                    "areas": props.get("areaDesc", ""),
                    "onset": props.get("onset"),
                    "expires": props.get("expires"),
                })
        return {"alerts": alerts, "count": len(alerts)}
    except Exception as e:
        return {"alerts": [], "count": 0, "error": str(e)}
