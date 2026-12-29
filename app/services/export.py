"""CSV export of the defect registry, readable by Excel without import settings."""

import csv
import io

TYPE_LABELS = {
    "pothole": "Яма",
    "bump": "Кочка",
    "manhole": "Просевший люк",
    "marking": "Повреждённая разметка",
}
STATUS_LABELS = {
    "new": "Новый",
    "confirmed": "Подтверждён",
    "in_progress": "В работе",
    "fixed": "Устранён",
}
ROAD_LABELS = {"local": "Местная", "main": "Основная", "arterial": "Магистральная"}
HEADER = [
    "ID",
    "Тип",
    "Статус",
    "Приоритет",
    "Серьёзность",
    "Сообщений",
    "Класс дороги",
    "Стоимость, ₸",
    "Стоимость от, ₸",
    "Стоимость до, ₸",
    "Площадь, м²",
    "Широта",
    "Долгота",
    "Первое сообщение",
]


def defects_csv(items: list[dict]) -> str:
    """Semicolon-separated CSV with a UTF-8 BOM and decimal commas (ru locale)."""
    buffer = io.StringIO()
    buffer.write("\ufeff")
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(HEADER)
    for d in items:
        writer.writerow(
            [
                d["id"],
                TYPE_LABELS[d["defect_type"]],
                STATUS_LABELS[d["status"]],
                f"{d['priority']:.4f}".replace(".", ","),
                d["max_severity"],
                d["confirmations_count"],
                ROAD_LABELS[d["road_class"]],
                d["estimated_cost"],
                d["cost_low"],
                d["cost_high"],
                "" if d["area_m2"] is None else f"{d['area_m2']:.1f}".replace(".", ","),
                f"{d['lat']:.6f}".replace(".", ","),
                f"{d['lon']:.6f}".replace(".", ","),
                d["first_reported_at"].date().isoformat(),
            ]
        )
    return buffer.getvalue()
