from typing import Literal, Optional
from pydantic import BaseModel, Field, field_validator


class RangeSearchInput(BaseModel):
    """Input para el scraper por rango geográfico."""

    query: str = Field(..., min_length=1, description="Término de búsqueda")
    center_location: str = Field(..., description="Ubicación central (ej: 'Lanús')")
    radius_km: int = Field(default=15, ge=1, le=500, description="Radio en km")
    days_recent: Optional[int] = Field(
        default=None,
        ge=1,
        le=365,
        description="Filtrar posts de los últimos N días. None = sin filtro.",
    )
    max_posts: int = Field(default=50, ge=1, le=500)
    sort_by: Literal["date", "relevance"] = "date"

    @field_validator("query")
    @classmethod
    def strip_query(cls, v: str) -> str:
        return v.strip()

    @field_validator("center_location")
    @classmethod
    def strip_location(cls, v: str) -> str:
        return v.strip()


class CitySearchInput(BaseModel):
    """Input para el scraper por lista de ciudades específicas."""

    query: str = Field(..., min_length=1, description="Término de búsqueda")
    cities: list[str] = Field(..., min_length=1, description="Lista de ciudades a buscar")
    days_recent: Optional[int] = Field(
        default=None,
        ge=1,
        le=365,
        description="Filtrar posts de los últimos N días. None = sin filtro.",
    )
    max_posts_per_city: int = Field(default=50, ge=1, le=500)
    max_posts_total: Optional[int] = Field(
        default=None,
        ge=1,
        description="Cap global de posts. None = sin cap.",
    )

    @field_validator("query")
    @classmethod
    def strip_query(cls, v: str) -> str:
        return v.strip()

    @field_validator("cities")
    @classmethod
    def validate_cities(cls, v: list[str]) -> list[str]:
        cleaned = [c.strip() for c in v if c.strip()]
        if not cleaned:
            raise ValueError("La lista de ciudades no puede estar vacía")
        return cleaned
