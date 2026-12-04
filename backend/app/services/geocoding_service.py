"""
OpenStreetMap Nominatim Geocoding Service with caching & progressive fallbacks.
Populates real latitude/longitude coordinates without requiring a paid Google Maps key.
"""
import json
import logging
import os
import time
import urllib.parse
import urllib.request
from typing import Dict, Optional, Tuple

logger = logging.getLogger(__name__)

# In-memory cache: cache_key -> (timestamp, (lat, lon) or None)
_GEOCODE_CACHE: Dict[Tuple[str, str, str, str, str], Tuple[float, Optional[Tuple[float, float]]]] = {}
_CACHE_TTL_SUCCESS_SEC = 86400  # 24h
_CACHE_TTL_MISS_SEC = 300       # 5m


class GeocodingService:
    @staticmethod
    def _query_nominatim(query: str, country_code: str = "in") -> Optional[Tuple[float, float]]:
        """Query OpenStreetMap Nominatim search API for the top matching coordinate pair."""
        clean_q = (query or "").strip()
        if not clean_q:
            return None

        params = {
            "q": clean_q,
            "format": "json",
            "limit": "1",
        }
        if country_code:
            params["countrycodes"] = country_code

        url = f"https://nominatim.openstreetmap.org/search?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "KitchenVerse-UnifiedPlatform/1.0 (geocoding)"},
        )
        try:
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
                if isinstance(payload, list) and payload:
                    lat = float(payload[0]["lat"])
                    lon = float(payload[0]["lon"])
                    if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
                        return round(lat, 6), round(lon, 6)
        except Exception as exc:
            logger.debug("Nominatim lookup failed for %r: %s", clean_q, exc)
        return None

    @staticmethod
    def geocode_address(
        address: Optional[str] = None,
        city: Optional[str] = None,
        state: Optional[str] = None,
        postal_code: Optional[str] = None,
        country: str = "India",
    ) -> Optional[Tuple[float, float]]:
        """
        Resolve real geographic coordinates for an address via OpenStreetMap Nominatim.
        Tries full address first, then progressively broader locality/city fallbacks.
        """
        norm_addr = (address or "").strip()
        norm_city = (city or "").strip()
        norm_state = (state or "").strip()
        norm_postal = (postal_code or "").strip()
        norm_country = (country or "India").strip()

        if not any([norm_addr, norm_city, norm_postal]):
            return None

        cache_key = (
            norm_addr.lower(),
            norm_city.lower(),
            norm_state.lower(),
            norm_postal.lower(),
            norm_country.lower(),
        )
        now = time.time()
        cached = _GEOCODE_CACHE.get(cache_key)
        if cached is not None:
            ts, coords = cached
            ttl = _CACHE_TTL_SUCCESS_SEC if coords is not None else _CACHE_TTL_MISS_SEC
            if now - ts < ttl:
                return coords

        # Skip live external HTTP calls during pytest unless _query_nominatim is monkeypatched
        is_pytest = "PYTEST_CURRENT_TEST" in os.environ
        query_fn = GeocodingService._query_nominatim
        is_mocked = getattr(query_fn, "__module__", "") != __name__
        if is_pytest and not is_mocked:
            return None

        # Normalize common abbreviations
        city_clean = norm_city
        if city_clean.lower() in ("han", "hanumakonda", "hanamkonda"):
            city_clean = "Hanamkonda"
        elif city_clean.lower() in ("blr", "bangalore", "bengaluru"):
            city_clean = "Bengaluru"

        candidates = []

        def add_candidate(parts):
            joined = ", ".join(p.strip() for p in parts if p and p.strip())
            if joined and joined not in candidates:
                candidates.append(joined)

        # 1. Exact address + city + state + postal + country
        add_candidate([norm_addr, city_clean, norm_state, norm_postal, norm_country])
        # 2. Address + city + country
        add_candidate([norm_addr, city_clean, norm_country])
        # 3. Last comma-segment of street/locality + city + country (e.g., "Plot 5, Sneha Nagar")
        if "," in norm_addr:
            addr_parts = [p.strip() for p in norm_addr.split(",") if p.strip()]
            for segment in reversed(addr_parts):
                add_candidate([segment, city_clean, norm_country])
                if len(candidates) >= 5:
                    break
        # 4. Postal code + city + country
        if norm_postal:
            add_candidate([norm_postal, city_clean, norm_country])
        # 5. City + state + country / City + country
        if city_clean:
            add_candidate([city_clean, norm_state, norm_country])
            add_candidate([city_clean, norm_country])

        resolved: Optional[Tuple[float, float]] = None
        for term in candidates[:5]:
            resolved = GeocodingService._query_nominatim(term)
            if resolved is not None:
                break

        _GEOCODE_CACHE[cache_key] = (now, resolved)
        return resolved

