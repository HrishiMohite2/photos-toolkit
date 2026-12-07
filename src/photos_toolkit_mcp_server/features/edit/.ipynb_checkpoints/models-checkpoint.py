"""Pydantic models for the edit feature."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class CropCandidate(BaseModel):
    """One suggested crop rectangle. Pixels count from the top-left corner; right and bottom are exclusive,
    so the cropped picture is (right - left) wide and (bottom - top) high."""

    left: int = Field(ge=0)
    top: int = Field(ge=0)
    right: int = Field(gt=0)
    bottom: int = Field(gt=0)
    confidence: Literal["sure", "check"] = Field(
        description="sure = the picture has clear edges. check = something next to it might be part of the picture, so a person should look."
    )
    reason: str = Field(description="One plain sentence saying why")

    @property
    def box(self) -> tuple[int, int, int, int]:
        return (self.left, self.top, self.right, self.bottom)

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    def removed_fraction(self, image_width: int, image_height: int) -> float:
        """How much of the image this crop would cut away (0 = nothing, 0.5 = half)."""
        return 1.0 - (self.width * self.height) / float(image_width * image_height)