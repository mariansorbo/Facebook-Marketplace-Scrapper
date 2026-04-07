import re
from unidecode import unidecode
from utils.logger import get_logger

logger = get_logger(__name__)


# Mapa de aliases → nombre canónico normalizado
CITY_ALIASES: dict[str, str] = {
    # CABA
    "caba": "ciudad autonoma de buenos aires",
    "capital federal": "ciudad autonoma de buenos aires",
    "capital": "ciudad autonoma de buenos aires",
    "buenos aires capital": "ciudad autonoma de buenos aires",
    "ciudad de buenos aires": "ciudad autonoma de buenos aires",
    "ciudad autonoma de buenos aires": "ciudad autonoma de buenos aires",
    # GBA comunes
    "lanus": "lanus",
    "lanus oeste": "lanus",
    "lanus este": "lanus",
    "lomas de zamora": "lomas de zamora",
    "quilmes": "quilmes",
    "quilmes oeste": "quilmes",
    "avellaneda": "avellaneda",
    "florencio varela": "florencio varela",
    "berazategui": "berazategui",
    "almirante brown": "almirante brown",
    "esteban echeverria": "esteban echeverria",
    "ezeiza": "ezeiza",
    "presidente peron": "presidente peron",
    "san vicente": "san vicente",
    "la matanza": "la matanza",
    "ramos mejia": "ramos mejia",
    "san justo": "san justo",
    "moreno": "moreno",
    "merlo": "merlo",
    "moron": "moron",
    "ituzaingo": "ituzaingo",
    "hurlingham": "hurlingham",
    "tres de febrero": "tres de febrero",
    "san martin": "san martin",
    "vicente lopez": "vicente lopez",
    "san isidro": "san isidro",
    "tigre": "tigre",
    "escobar": "escobar",
    "pilar": "pilar",
    "malvinas argentinas": "malvinas argentinas",
    "jose c paz": "jose c paz",
    "san miguel": "san miguel",
    "florestal": "florestal",
    "berisso": "berisso",
    "ensenada": "ensenada",
    "la plata": "la plata",
    # Otros
    "rosario": "rosario",
    "cordoba": "cordoba",
    "mendoza": "mendoza",
}

# Mapa de nombre canónico → slug de FB Marketplace
CITY_SLUG_MAP: dict[str, str] = {
    "ciudad autonoma de buenos aires": "buenos-aires",
    "lanus": "lanus",
    "lomas de zamora": "lomas-de-zamora",
    "quilmes": "quilmes",
    "avellaneda": "avellaneda",
    "florencio varela": "florencio-varela",
    "berazategui": "berazategui",
    "almirante brown": "almirante-brown",
    "esteban echeverria": "esteban-echeverria",
    "ezeiza": "ezeiza",
    "presidente peron": "presidente-peron",
    "la matanza": "la-matanza",
    "ramos mejia": "ramos-mejia",
    "san justo": "san-justo",
    "moreno": "moreno",
    "merlo": "merlo",
    "moron": "moron",
    "ituzaingo": "ituzaingo",
    "hurlingham": "hurlingham",
    "tres de febrero": "tres-de-febrero",
    "san martin": "san-martin",
    "vicente lopez": "vicente-lopez",
    "san isidro": "san-isidro",
    "tigre": "tigre",
    "escobar": "escobar",
    "pilar": "pilar",
    "malvinas argentinas": "malvinas-argentinas",
    "jose c paz": "jose-c-paz",
    "san miguel": "san-miguel",
    "la plata": "la-plata",
    "rosario": "rosario",
    "cordoba": "cordoba",
    "mendoza": "mendoza",
}


class CityNormalizer:
    """
    Normaliza nombres de ciudades a una forma canónica y genera slugs para URLs de FB.
    """

    @staticmethod
    def _raw_normalize(text: str) -> str:
        """Quita tildes, pasa a minúsculas, limpia espacios."""
        text = unidecode(text).lower().strip()
        text = re.sub(r"\s+", " ", text)
        return text

    @classmethod
    def normalize(cls, location_text: str) -> str:
        """
        Normaliza un texto de ubicación (como aparece en FB) a un nombre canónico.

        Maneja casos como:
        - "Lanús" → "lanus"
        - "Lanús, Buenos Aires" → "lanus"
        - "CABA" → "ciudad autonoma de buenos aires"

        Returns:
            Nombre canónico normalizado (sin tildes, minúsculas).
        """
        if not location_text:
            return ""

        # Quitar todo lo que venga después de "·" (suele ser el tiempo)
        text = location_text.split("·")[0]

        # Quitar todo lo que venga después de "," (suele ser la provincia)
        text = text.split(",")[0]

        normalized = cls._raw_normalize(text)

        # Buscar en aliases
        canonical = CITY_ALIASES.get(normalized, normalized)
        return canonical

    @classmethod
    def to_fb_slug(cls, city_name: str) -> str:
        """
        Convierte un nombre de ciudad a su slug para la URL de FB Marketplace.

        Ejemplo: "Lomas de Zamora" → "lomas-de-zamora"
        Si no está en el mapa, genera un slug genérico.

        Returns:
            Slug para usar en https://www.facebook.com/marketplace/{slug}/search/
        """
        canonical = cls.normalize(city_name)
        slug = CITY_SLUG_MAP.get(canonical)

        if slug:
            return slug

        # Fallback: generar slug desde el nombre normalizado
        logger.warning(
            f"Ciudad '{city_name}' no encontrada en CITY_SLUG_MAP. "
            f"Generando slug genérico desde '{canonical}'."
        )
        return re.sub(r"\s+", "-", canonical)

    @classmethod
    def match_to_list(cls, location_text: str, city_list: list[str]) -> str | None:
        """
        Intenta matchear el location_text de un post contra una lista de ciudades de input.

        Útil para el city scraper para confirmar que el post pertenece a la ciudad buscada.

        Returns:
            El nombre original de la ciudad de la lista si hay match, None si no.
        """
        normalized_location = cls.normalize(location_text)

        for city in city_list:
            if cls.normalize(city) == normalized_location:
                return city

        # Fallback: verificar si la ciudad normalizada contiene la ciudad de la lista
        for city in city_list:
            if cls.normalize(city) in normalized_location:
                return city

        return None
