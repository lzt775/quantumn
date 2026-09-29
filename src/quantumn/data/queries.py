"""Combine named queries without depending on any particular factor algorithm."""

from __future__ import annotations

from collections.abc import Iterable

from quantumn.factors.base import FactorFeature


BASE_QUOTE_FEATURES = (
    FactorFeature("open", "$open"),
    FactorFeature("close", "$close"),
    FactorFeature("volume", "$volume"),
)


def merge_feature_queries(*groups: Iterable[FactorFeature]) -> tuple[FactorFeature, ...]:
    queries: dict[str, FactorFeature] = {}
    for group in groups:
        for feature in group:
            if feature.name in queries and queries[feature.name] != feature:
                raise ValueError(f"conflicting expression for feature {feature.name!r}")
            queries[feature.name] = feature
    return tuple(queries.values())
