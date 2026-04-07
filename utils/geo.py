import asyncio
from math import atan2, cos, radians, sin, sqrt
from functools import lru_cache
from typing import Optional

from geopy.geocoders import Nominatim
from geopy.exc import GeocoderTimedOut, GeocoderServiceError

from config.settings import settings
from utils.logger import get_logger

logger = get_logger(__name__)


class GeoUtils:
    """Geocoding y cálculo de distancias geográficas."""

    _geocoder: Nominatim | None = None
    _cache: dict[str, tuple[float, float]] = {}

    @classmethod
    def _get_geocoder(cls) -> Nominatim:
        if cls._geocoder is None:
            cls._geocoder = Nominatim(
                user_agent=settings.nominatim_user_agent,
                timeout=settings.geocode_timeout,
            )
        return cls._geocoder

    @classmethod
    def geocode(cls, location: str) -> Optional[tuple[float, float]]:
        """
        Convierte un nombre de ciudad/ubicación a coordenadas (lat, lon).
        Usa caché en memoria para evitar requests repetidos.

        Returns:
            (latitude, longitude) o None si no se pudo geocodear.
        """
        cache_key = location.lower().strip()

        if settings.geocode_cache_enabled and cache_key in cls._cache:
            logger.debug(f"Cache hit geocoding: {location}")
            return cls._cache[cache_key]

        geocoder = cls._get_geocoder()

        try:
            result = geocoder.geocode(location)
            if result:
                coords = (result.latitude, result.longitude)
                if settings.geocode_cache_enabled:
                    cls._cache[cache_key] = coords
                logger.debug(f"Geocoded '{location}' → {coords}")
                return coords
            else:
                logger.warning(f"No se pudo geocodear: '{location}'")
                return None
        except GeocoderTimedOut:
            logger.error(f"Timeout geocodificando: '{location}'")
            return None
        except GeocoderServiceError as e:
            logger.error(f"Error del servicio de geocoding para '{location}': {e}")
            return None

    @staticmethod
    def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        """
        Calcula la distancia en km entre dos puntos usando la fórmula de Haversine.

        Args:
            lat1, lon1: Coordenadas del punto de origen.
            lat2, lon2: Coordenadas del punto destino.

        Returns:
            Distancia en kilómetros.
        """
        R = 6371.0  # Radio de la Tierra en km

        dlat = radians(lat2 - lat1)
        dlon = radians(lon2 - lon1)

        a = (
            sin(dlat / 2) ** 2
            + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
        )
        c = 2 * atan2(sqrt(a), sqrt(1 - a))

        return R * c

    @classmethod
    def distance_between(cls, location_a: str, location_b: str) -> Optional[float]:
        """
        Calcula la distancia en km entre dos ciudades por nombre.

        Returns:
            Distancia en km, o None si no se pudo geocodear alguna de las dos.
        """
        coords_a = cls.geocode(location_a)
        coords_b = cls.geocode(location_b)

        if coords_a is None or coords_b is None:
            return None

        return cls.haversine(*coords_a, *coords_b)

    @classmethod
    def distance_from_point(
        cls,
        lat: float,
        lon: float,
        target_location: str,
    ) -> Optional[float]:
        """
        Calcula la distancia en km desde un punto (lat, lon) a una ciudad.

        Returns:
            Distancia en km, o None si no se pudo geocodear la ciudad.
        """
        coords = cls.geocode(target_location)
        if coords is None:
            return None
        return cls.haversine(lat, lon, *coords)
