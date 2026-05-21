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
