from datetime import datetime
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, computed_field


class MarketplacePost(BaseModel):
    """Representa un posteo extraído de Facebook Marketplace."""

    # Identificación
    post_id: str = Field(..., description="ID extraído de la URL del posteo")
    url: str = Field(..., description="URL completa al posteo")

    # Contenido
    title: str = Field(default="", description="Título del posteo")
    price: Optional[str] = Field(default=None, description="Precio como texto raw: '$45.000'")
    price_numeric: Optional[float] = Field(default=None, description="Precio parseado como número")
    description: Optional[str] = Field(default=None, description="Descripción (v2: requiere entrar al detalle)")
    image: Optional[str] = Field(default=None, description="URL de la imagen principal")
    seller_name: Optional[str] = Field(default=None, description="Nombre del vendedor")

    # Ubicación
    location_text: Optional[str] = Field(default=None, description="Texto de ubicación raw de la card")
    location_detail: Optional[str] = Field(default=None, description="Ubicación completa extraída del posteo individual")
    normalized_city: Optional[str] = Field(default=None, description="Ciudad normalizada")
    distance_km: Optional[float] = Field(
        default=None,
        description="Distancia al punto central en km (solo range scraper)",
    )

    # Tiempo
    listed_text: Optional[str] = Field(default=None, description="Texto de antigüedad raw: 'hace 2 horas'")
    listed_at_estimated: Optional[datetime] = Field(
        default=None,
        description="Fecha estimada de publicación derivada de listed_text",
    )

    # Metadata
    scraped_at: datetime = Field(default_factory=datetime.utcnow)
    scraper_type: Literal["range", "city"] = Field(..., description="Tipo de scraper que generó el post")
    search_context: dict[str, Any] = Field(
        default_factory=dict,
        description="Parámetros de búsqueda que originaron este resultado",
    )

    @computed_field
    @property
    def is_price_available(self) -> bool:
        return self.price_numeric is not None

    def to_dict(self) -> dict:
        data = self.model_dump()
        # Serializar datetimes como ISO strings
        if data.get("scraped_at"):
            data["scraped_at"] = self.scraped_at.isoformat()
        if data.get("listed_at_estimated"):
            data["listed_at_estimated"] = self.listed_at_estimated.isoformat()
        return data

    class Config:
        populate_by_name = True
