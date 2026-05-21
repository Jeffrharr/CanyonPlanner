from __future__ import annotations

from dataclasses import dataclass

from .models import ExperienceLevel


@dataclass
class CanyonSpec:
    """Minimal stub — route specs are fetched live from canyoneeringusa.com by the agent."""
    name: str
    region: str
    trailhead_lat: float   # used only for OSRM drive time calculation
    trailhead_lon: float   # used only for OSRM drive time calculation
    experience_level: ExperienceLevel  # rough pre-filter
    typical_duration_hours: float  # rough pre-filter
    search_terms: list[str]
    watershed_regions: list[str]


CANYONS: list[CanyonSpec] = [
    CanyonSpec(
        name="Little Wild Horse",
        region="San Rafael Swell",
        trailhead_lat=38.6347,
        trailhead_lon=-110.8764,
        experience_level="beginner",
        typical_duration_hours=4.0,
        search_terms=[
            "Little Wild Horse canyon canyoneeringusa.com",
            "Little Wild Horse canyon trip report 2025 2026 site:roadtripwithryan.com",
            "Little Wild Horse slot canyon conditions recent",
        ],
        watershed_regions=["San Rafael River", "Eastern Utah"],
    ),
    CanyonSpec(
        name="Bell Canyon",
        region="San Rafael Swell",
        trailhead_lat=38.6300,
        trailhead_lon=-110.8900,
        experience_level="beginner",
        typical_duration_hours=4.0,
        search_terms=[
            "Bell Canyon San Rafael Swell canyoneeringusa.com",
            "Bell Canyon San Rafael trip report 2025 2026 site:roadtripwithryan.com",
        ],
        watershed_regions=["San Rafael River", "Eastern Utah"],
    ),
    CanyonSpec(
        name="Crack Canyon",
        region="San Rafael Swell",
        trailhead_lat=38.7400,
        trailhead_lon=-110.5440,
        experience_level="beginner",
        typical_duration_hours=3.0,
        search_terms=[
            "Crack Canyon San Rafael Swell canyoneeringusa.com",
            "Crack Canyon Utah trip report 2025 2026",
        ],
        watershed_regions=["San Rafael River", "Eastern Utah"],
    ),
    CanyonSpec(
        name="Ding & Dang Canyons",
        region="San Rafael Swell",
        trailhead_lat=38.7500,
        trailhead_lon=-110.5500,
        experience_level="beginner",
        typical_duration_hours=4.0,
        search_terms=[
            "Ding Dang Canyon San Rafael Swell canyoneeringusa.com",
            "Ding Dang canyon Utah trip report 2025 2026",
        ],
        watershed_regions=["San Rafael River", "Eastern Utah"],
    ),
    CanyonSpec(
        name="Leprechaun Canyon",
        region="Hanksville",
        trailhead_lat=38.3600,
        trailhead_lon=-110.5800,
        experience_level="beginner",
        typical_duration_hours=3.0,
        search_terms=[
            "Leprechaun Canyon Utah canyoneeringusa.com",
            "Leprechaun Canyon Hanksville trip report 2025 2026",
        ],
        watershed_regions=["Dirty Devil River", "Eastern Utah"],
    ),
    CanyonSpec(
        name="Peek-a-boo Gulch",
        region="Escalante",
        trailhead_lat=37.7700,
        trailhead_lon=-111.4900,
        experience_level="beginner",
        typical_duration_hours=4.0,
        search_terms=[
            "Peek-a-boo Gulch Escalante canyoneeringusa.com",
            "Peekaboo Dry Fork Escalante trip report 2025 2026 site:roadtripwithryan.com",
        ],
        watershed_regions=["Escalante River", "Grand Staircase"],
    ),
    CanyonSpec(
        name="Spooky Gulch",
        region="Escalante",
        trailhead_lat=37.7700,
        trailhead_lon=-111.4900,
        experience_level="beginner",
        typical_duration_hours=3.0,
        search_terms=[
            "Spooky Gulch Escalante canyoneeringusa.com",
            "Spooky Gulch canyon trip report 2025 2026",
        ],
        watershed_regions=["Escalante River", "Grand Staircase"],
    ),
    CanyonSpec(
        name="Zebra Slot",
        region="Escalante",
        trailhead_lat=37.7800,
        trailhead_lon=-111.4800,
        experience_level="beginner",
        typical_duration_hours=4.0,
        search_terms=[
            "Zebra Slot canyon Escalante canyoneeringusa.com",
            "Zebra Slot canyon trip report 2025 2026 site:roadtripwithryan.com",
        ],
        watershed_regions=["Escalante River", "Grand Staircase"],
    ),
    CanyonSpec(
        name="Willis Creek",
        region="Bryce Canyon area",
        trailhead_lat=37.5600,
        trailhead_lon=-112.1200,
        experience_level="beginner",
        typical_duration_hours=3.0,
        search_terms=[
            "Willis Creek slot canyon Utah canyoneeringusa.com",
            "Willis Creek canyon trip report 2025 2026",
        ],
        watershed_regions=["Paria River", "Southern Utah"],
    ),
    CanyonSpec(
        name="Buckskin Gulch",
        region="Paria Plateau",
        trailhead_lat=37.0800,
        trailhead_lon=-112.0200,
        experience_level="intermediate",
        typical_duration_hours=11.0,
        search_terms=[
            "Buckskin Gulch canyoneeringusa.com",
            "Buckskin Gulch trip report 2025 2026 site:roadtripwithryan.com",
            "Buckskin Gulch conditions potholes Wire Pass",
        ],
        watershed_regions=["Paria River", "Southern Utah"],
    ),
    CanyonSpec(
        name="The Narrows (bottom-up)",
        region="Zion National Park",
        trailhead_lat=37.2980,
        trailhead_lon=-112.9474,
        experience_level="beginner",
        typical_duration_hours=6.0,
        search_terms=[
            "Zion Narrows bottom up canyoneeringusa.com",
            "Zion Narrows trip report water level 2025 2026 site:roadtripwithryan.com",
        ],
        watershed_regions=["Virgin River", "Zion", "Southern Utah"],
    ),
    CanyonSpec(
        name="Kanarra Creek",
        region="Kolob Canyon",
        trailhead_lat=37.5380,
        trailhead_lon=-113.1760,
        experience_level="beginner",
        typical_duration_hours=4.0,
        search_terms=[
            "Kanarra Creek canyon canyoneeringusa.com",
            "Kanarra Creek trip report 2025 2026 site:roadtripwithryan.com",
        ],
        watershed_regions=["Virgin River", "Southern Utah"],
    ),
    CanyonSpec(
        name="Pine Creek Canyon",
        region="Zion National Park",
        trailhead_lat=37.2100,
        trailhead_lon=-112.9450,
        experience_level="intermediate",
        typical_duration_hours=4.0,
        search_terms=[
            "Pine Creek Canyon Zion canyoneeringusa.com",
            "Pine Creek Canyon Zion trip report 2025 2026 site:roadtripwithryan.com",
        ],
        watershed_regions=["Virgin River", "Zion", "Southern Utah"],
    ),
    CanyonSpec(
        name="The Subway",
        region="Zion National Park",
        trailhead_lat=37.3600,
        trailhead_lon=-113.0600,
        experience_level="intermediate",
        typical_duration_hours=8.5,
        search_terms=[
            "Zion Subway Left Fork canyoneeringusa.com",
            "Zion Subway trip report 2025 2026 site:roadtripwithryan.com",
        ],
        watershed_regions=["Virgin River", "Zion", "Southern Utah"],
    ),
    CanyonSpec(
        name="Mystery Canyon",
        region="Zion National Park",
        trailhead_lat=37.3050,
        trailhead_lon=-112.9400,
        experience_level="intermediate",
        typical_duration_hours=6.5,
        search_terms=[
            "Mystery Canyon Zion canyoneeringusa.com",
            "Mystery Canyon Zion trip report 2025 2026 site:roadtripwithryan.com",
        ],
        watershed_regions=["Virgin River", "Zion", "Southern Utah"],
    ),
    CanyonSpec(
        name="Neon Canyon",
        region="Escalante",
        trailhead_lat=37.7900,
        trailhead_lon=-111.2700,
        experience_level="intermediate",
        typical_duration_hours=6.5,
        search_terms=[
            "Neon Canyon Golden Cathedral Escalante canyoneeringusa.com",
            "Neon Canyon Escalante trip report 2025 2026 site:roadtripwithryan.com",
        ],
        watershed_regions=["Escalante River", "Grand Staircase"],
    ),
    CanyonSpec(
        name="Choprock Canyon",
        region="Escalante",
        trailhead_lat=37.8100,
        trailhead_lon=-111.3400,
        experience_level="intermediate",
        typical_duration_hours=8.0,
        search_terms=[
            "Choprock Canyon Escalante canyoneeringusa.com",
            "Choprock Canyon trip report 2025 2026 site:roadtripwithryan.com",
        ],
        watershed_regions=["Escalante River", "Grand Staircase"],
    ),
    CanyonSpec(
        name="Coyote Gulch",
        region="Escalante",
        trailhead_lat=37.5900,
        trailhead_lon=-111.4000,
        experience_level="intermediate",
        typical_duration_hours=9.0,
        search_terms=[
            "Coyote Gulch Escalante canyoneeringusa.com",
            "Coyote Gulch trip report 2025 2026 site:roadtripwithryan.com",
        ],
        watershed_regions=["Escalante River", "Grand Staircase"],
    ),
    CanyonSpec(
        name="Sandthrax",
        region="San Rafael Swell",
        trailhead_lat=38.5900,
        trailhead_lon=-110.7600,
        experience_level="intermediate",
        typical_duration_hours=5.5,
        search_terms=[
            "Sandthrax canyon San Rafael Swell canyoneeringusa.com",
            "Sandthrax canyon trip report 2025 2026",
        ],
        watershed_regions=["San Rafael River", "Eastern Utah"],
    ),
    CanyonSpec(
        name="Death Hollow",
        region="Escalante",
        trailhead_lat=37.8200,
        trailhead_lon=-111.6000,
        experience_level="expert",
        typical_duration_hours=11.0,
        search_terms=[
            "Death Hollow Escalante canyoneeringusa.com",
            "Death Hollow Escalante trip report 2025 2026",
        ],
        watershed_regions=["Escalante River", "Grand Staircase"],
    ),
    CanyonSpec(
        name="Black Box of the San Rafael",
        region="San Rafael Swell",
        trailhead_lat=38.9000,
        trailhead_lon=-110.8000,
        experience_level="expert",
        typical_duration_hours=12.0,
        search_terms=[
            "Black Box San Rafael River canyoneeringusa.com",
            "Black Box San Rafael trip report 2025 2026",
        ],
        watershed_regions=["San Rafael River", "Eastern Utah"],
    ),
]

_EXPERIENCE_RANK = {"beginner": 0, "intermediate": 1, "expert": 2}


def filter_canyons(
    max_duration: float,
    experience: list[ExperienceLevel],  # explicit allowlist — not a ceiling; see DECISIONS.md
    drive_times: dict[str, float] | None = None,
    max_drive_hours: float = 8.0,
    max_candidates: int = 8,
) -> list[CanyonSpec]:
    allowed = set(experience)
    # Sort key uses max_rank so canyons at the top of the requested range come first
    max_rank = max(_EXPERIENCE_RANK[e] for e in experience)

    result = []
    for canyon in CANYONS:
        # Rough duration pre-filter (generous: 1.5× to account for fast parties)
        if canyon.typical_duration_hours > max_duration * 1.5:
            continue
        if canyon.experience_level not in allowed:
            continue
        # Only exclude if drive time is *known* to exceed the limit
        dt = (drive_times or {}).get(canyon.name)
        if dt is not None and dt > max_drive_hours:
            continue
        result.append(canyon)

    def sort_key(c: CanyonSpec) -> tuple:
        dt = (drive_times or {}).get(c.name, 99.0)
        # Prefer canyons closer to the top of the requested range
        exp_diff = abs(_EXPERIENCE_RANK[c.experience_level] - max_rank)
        return (dt, exp_diff)

    result.sort(key=sort_key)
    return result[:max_candidates]
