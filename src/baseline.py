import re

import pymupdf

from src.schema import DatasheetData, ParamValue

NUM = r"(\d+(?:\.\d+)?)"
SIZE_UNIT = r"(K|M)?\s*(?:bytes?|B)\b"


def _norm(text: str) -> str:
    """Один рядок, єдиний вигляд мінуса й тире."""
    text = text.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
    return " ".join(text.split())


def _kb(number: str, unit: str | None) -> float:
    n = float(number)
    unit = (unit or "").upper()
    if unit == "M":
        return n * 1024
    if unit == "K":
        return n
    return n / 1024


def _search(pages, rx):
    """Перший збіг у документі: (match, сторінка, цитата)."""
    for page, text in pages:
        m = rx.search(text)
        if m:
            s, e = max(0, m.start() - 15), min(len(text), m.end() + 15)
            return m, page, text[s:e]
    return None


def _after_keyword(pages, kw, rx, window=100):
    """Перший збіг rx не далі за `window` символів після ключового слова kw."""
    for page, text in pages:
        for k in kw.finditer(text):
            seg = text[k.start(): k.end() + window]
            m = rx.search(seg)
            if m:
                return m, page, seg[: m.end()]
    return None


def _pv(value, unit, page, evidence) -> ParamValue:
    return ParamValue(found=True, value=value, unit=unit, page=page, evidence=evidence)


def _none() -> ParamValue:
    return ParamValue(found=False)


def _memory(pages, kw_word: str) -> ParamValue:
    """Розмір пам'яті: «N Kbytes ... flash» або «flash ... N Kbytes»."""
    rxs = [
        re.compile(rf"{NUM}\s*{SIZE_UNIT}[^.;•]{{0,60}}?\b{kw_word}\b", re.I),
        re.compile(rf"\b{kw_word}\b[^.;•]{{0,25}}?{NUM}\s*{SIZE_UNIT}", re.I),
        re.compile(rf"\b{kw_word}\b\s*-?\s*K?bytes\s*{NUM}", re.I),
    ]
    for i, rx in enumerate(rxs):
        hit = _search(pages, rx)
        if hit:
            m, page, ev = hit
            if i == 2:
                return _pv(float(m.group(1)), "KB", page, ev)
            return _pv(_kb(m.group(1), m.group(2)), "KB", page, ev)
    return _none()


def extract_by_rules(pdf_path: str) -> DatasheetData:
    """Базовий метод для PDF-файлу."""
    doc = pymupdf.open(pdf_path)
    try:
        pages = [(i, p.get_text()) for i, p in enumerate(doc, start=1)]
    finally:
        doc.close()
    return rules_from_pages(pages)


def rules_from_pages(raw_pages: list[tuple[int, str]]) -> DatasheetData:
    """Базовий метод: шаблони (регулярні вирази) без LLM і без урахування варіанта пристрою."""
    pages = [(n, _norm(t)) for n, t in raw_pages]

    # напруга живлення: діапазон «X - Y V» поруч зі словами supply / operating / VDD / VCC
    volt = _after_keyword(
        pages, re.compile(r"supply|operating voltage|\bVDD\b|\bVCC\b", re.I),
        re.compile(rf"{NUM}\s*V?\s*(?:to|-|~)\s*\+?{NUM}\s*V\b", re.I))
    if volt is None:  # «2.0 to 3.6 V application supply»
        volt = _search(pages, re.compile(
            rf"{NUM}\s*V?\s*(?:to|-|~)\s*\+?{NUM}\s*V\s*(?:application\s*)?(?:supply|operating)", re.I))
    v_min = _pv(float(volt[0].group(1)), "V", volt[1], volt[2]) if volt else _none()
    v_max = _pv(float(volt[0].group(2)), "V", volt[1], volt[2]) if volt else _none()

    # тактова частота
    clock = None
    for rx in (re.compile(rf"up to\s*{NUM}\s*MHz", re.I),
               re.compile(rf"{NUM}\s*MHz\s*(?:maximum|max)", re.I),
               re.compile(rf"(?:maximum|max)[^.;]{{0,30}}?{NUM}\s*MHz", re.I)):
        clock = _search(pages, rx)
        if clock:
            break
    f_max = _pv(float(clock[0].group(1)), "MHz", clock[1], clock[2]) if clock else _none()

    # температура: «-40 to +85 °C»
    temp = _after_keyword(
        pages, re.compile(r"temperature", re.I),
        re.compile(r"(-\s*\d+)\s*°?\s*C?\s*(?:to|-|~)\s*\+?\s*(\d+)\s*°?\s*C", re.I), window=120)
    t_min = _pv(float(temp[0].group(1).replace(" ", "")), "C", temp[1], temp[2]) if temp else _none()
    t_max = _pv(float(temp[0].group(2)), "C", temp[1], temp[2]) if temp else _none()

    # лінії вводу-виводу
    gpio = _search(pages, re.compile(
        rf"{NUM}\s*(?:programmable\s*)?(?:general[- ]purpose\s*)?(?:I/O\s*lines|I/Os|GPIOs?)", re.I))
    gpio_pv = _pv(float(gpio[0].group(1)), "pcs", gpio[1], gpio[2]) if gpio else _none()

    # АЦП
    adc = _search(pages, re.compile(
        rf"{NUM}[- ]bit[^.;]{{0,30}}?(?:ADC|A/D|analog-to-digital)", re.I))
    adc_pv = _pv(float(adc[0].group(1)), "bit", adc[1], adc[2]) if adc else _none()

    return DatasheetData(
        device_name=None,
        supply_voltage_min=v_min, supply_voltage_max=v_max, max_clock_frequency=f_max,
        flash_memory=_memory(pages, "flash"), sram=_memory(pages, "sram"),
        eeprom=_memory(pages, "eeprom"),
        operating_temp_min=t_min, operating_temp_max=t_max,
        gpio_count=gpio_pv, adc_resolution=adc_pv)