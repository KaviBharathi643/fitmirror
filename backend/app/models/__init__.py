"""SQLAlchemy 2.0 ORM models covering all 18 FitMirror core schema tables."""

from app.models.auth import (
    RefreshToken,
    RevokedAccessToken,
    User,
    UserIdentity,
    UserPreference,
)
from app.models.garments import Garment, GarmentAsset, WardrobeItem
from app.models.outfits import Outfit, OutfitItem
from app.models.privacy import AuditLog, ConsentRecord, DeletionRequest
from app.models.profiles import PersonProfile, PersonRepresentation
from app.models.tryon import GenerationCache, TryOnJob, TryOnResult

__all__ = [
    "AuditLog",
    "ConsentRecord",
    "DeletionRequest",
    "Garment",
    "GarmentAsset",
    "GenerationCache",
    "Outfit",
    "OutfitItem",
    "PersonProfile",
    "PersonRepresentation",
    "RefreshToken",
    "RevokedAccessToken",
    "TryOnJob",
    "TryOnResult",
    "User",
    "UserIdentity",
    "UserPreference",
    "WardrobeItem",
]
