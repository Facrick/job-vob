"""Общие вспомогательные виджеты для вкладок."""
from nicegui import ui


def _metric_card(label: str, value: str, icon: str, accent: str = "#a78bfa"):
    """KPI-карточка: иконка слева + подпись/число справа."""
    with ui.element("div").classes("vob-kpi").style(f"--vob-accent:{accent}"):
        with ui.element("div").classes("vob-kpi-icon"):
            ui.icon(icon).style(f"color:{accent};font-size:22px")
        with ui.element("div").classes("vob-kpi-text"):
            lbl = ui.label(label).classes("vob-kpi-label")
            val = ui.label(value).classes("vob-kpi-value")
    return val, lbl


def _section_head(icon: str, title: str, accent: str = "#a78bfa"):
    """Хедер секции: цветная иконка-плашка + заголовок (стиль референса).
    Возвращает row — вызывающий может дописать кнопки/селекты справа."""
    row = ui.row().classes("w-full items-center gap-2 no-wrap")
    with row:
        with ui.element("div").classes("vob-sec-icon").style(f"--vob-accent:{accent}"):
            ui.icon(icon)
        ui.label(title).classes("text-base font-semibold")
    return row


def _card(extra=""):
    """Карточка-контейнер: flex-колонка, не переносит контент, со скруглением."""
    return ui.card().classes(f"w-full no-wrap overflow-hidden {extra}").props(
        "flat bordered"
    )


def _scroll(extra=""):
    """Прокручиваемая колонка: полоса появляется только при переполнении."""
    return ui.column().classes(f"w-full vob-scroll {extra}").style(
        "flex:1 1 0;min-height:0"
    )


def _split(value=58, height: str | None = None):
    """Горизонтальный сплиттер с грипом.

    По умолчанию заполняет высоту вкладки (flex:1 1 0). Если задан height
    (например "440px"), берёт фиксированную высоту — нужно внутри прокручиваемого
    контейнера, где flex-растягивание схлопнуло бы панели в ноль.
    """
    style = f"height:{height};flex:0 0 auto" if height else "flex:1 1 0;min-height:0"
    sp = ui.splitter(value=value).classes("w-full").style(style)
    with sp.separator:
        ui.element("div").classes("vob-grip")
    return sp
