from math import asin, cos, isfinite, radians, sin, sqrt

from app.config import settings


def ensure_in_city(lat: float, lon: float) -> None:
    """The map, the prices and the appeal text are about one city."""
    if settings.city_radius_km <= 0:
        return
    centre_lat, centre_lon = radians(settings.map_lat), radians(settings.map_lon)
    point_lat, point_lon = radians(lat), radians(lon)
    half = (
        sin((point_lat - centre_lat) / 2) ** 2
        + cos(centre_lat) * cos(point_lat) * sin((point_lon - centre_lon) / 2) ** 2
    )
    distance = 2 * 6371 * asin(sqrt(half))
    if distance > settings.city_radius_km:
        raise ValueError(
            f"Это место в {round(distance)} км от Петропавловска. "
            "Сайт принимает сообщения только по городу и окрестностям"
        )


def parse_bbox(value: str | None) -> tuple[float, float, float, float] | None:
    if value is None:
        return None
    try:
        west, south, east, north = map(float, value.split(","))
    except ValueError as error:
        raise ValueError("bbox: нужны west,south,east,north") from error
    if not all(isfinite(v) for v in (west, south, east, north)) or not (
        -180 <= west < east <= 180 and -90 <= south < north <= 90
    ):
        raise ValueError("bbox: неверные границы")
    return west, south, east, north
