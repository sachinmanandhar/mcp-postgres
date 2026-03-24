"""Geometry serialization utilities for PostGIS data."""

from typing import Any

from shapely.geometry import mapping
from shapely.geometry.base import BaseGeometry


def serialize_geometry(geom: Any) -> dict | None:
    """Serialize a Shapely geometry to GeoJSON dict.

    Args:
        geom: Shapely geometry object or None

    Returns:
        GeoJSON dict like {"type": "Point", "coordinates": [lon, lat]}
        or None if input is None
    """
    if geom is None:
        return None
    if isinstance(geom, BaseGeometry):
        return mapping(geom)
    # Already a dict or other serialized form
    return geom


def serialize_row(row: dict[str, Any]) -> dict[str, Any]:
    """Serialize all geometry values in a row dict.

    Iterates through row values and converts any Shapely geometry
    objects to GeoJSON dicts for JSON serialization.

    Args:
        row: Database row as dict

    Returns:
        Row with geometry values converted to GeoJSON
    """
    result = {}
    for key, value in row.items():
        if isinstance(value, BaseGeometry):
            result[key] = serialize_geometry(value)
        else:
            result[key] = value
    return result


def serialize_results(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Serialize all geometry values in a list of row dicts.

    Args:
        rows: List of database rows as dicts

    Returns:
        Rows with geometry values converted to GeoJSON
    """
    return [serialize_row(row) for row in rows]
