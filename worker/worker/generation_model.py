"""Replaceable, model-neutral boundary for mesh generation."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Mapping, Protocol


def _string_mapping(values: Mapping[str, str], name: str) -> Mapping[str, str]:
    if not isinstance(values, Mapping):
        raise TypeError(f"{name} must be a string mapping")
    copied = dict(values)
    if any(not isinstance(key, str) or not isinstance(value, str) for key, value in copied.items()):
        raise TypeError(f"{name} must contain string keys and values")
    return MappingProxyType(copied)


@dataclass(frozen=True)
class GenerationModelRequest:
    """入力画像と条件。条件の名前・値はモデル境界で解釈する。"""

    generated_image: Path
    conditions: Mapping[str, str]

    def __post_init__(self) -> None:
        if not isinstance(self.generated_image, Path):
            raise TypeError("generated_image must be a Path")
        object.__setattr__(self, "conditions", _string_mapping(self.conditions, "conditions"))


@dataclass(frozen=True)
class GenerationModelResult:
    """モデルの不透明なメッシュ成果物、形式識別子、適用条件。"""

    mesh_data: bytes
    output_format_identifier: str
    applied_conditions: Mapping[str, str]

    def __post_init__(self) -> None:
        if not isinstance(self.mesh_data, bytes) or not self.mesh_data:
            raise TypeError("mesh_data must be non-empty bytes")
        if (
            not isinstance(self.output_format_identifier, str)
            or not self.output_format_identifier.strip()
        ):
            raise TypeError("output_format_identifier must be a non-empty string")
        object.__setattr__(
            self,
            "applied_conditions",
            _string_mapping(self.applied_conditions, "applied_conditions"),
        )


class GenerationModel(Protocol):
    """モデル実装が満たす契約。モデル固有の変換は実装の内側で行う。"""

    def generate(self, request: GenerationModelRequest) -> GenerationModelResult:
        """生成用画像と条件から、不透明な成果物、形式識別子、適用条件を返す。"""
        ...


class GenerationBoundary:
    """呼び出し側と交換可能な生成モデル実装をつなぐ境界。"""

    def __init__(self, model: GenerationModel):
        self._model = model

    def generate(
        self,
        generated_image: Path,
        conditions: Mapping[str, str],
    ) -> GenerationModelResult:
        request = GenerationModelRequest(generated_image, conditions)
        result = self._model.generate(request)
        if not isinstance(result, GenerationModelResult):
            raise TypeError("generation model must return GenerationModelResult")
        return result
