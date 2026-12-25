import io
import json
import os
import shutil
from pathlib import Path

import pandas as pd
import streamlit as st
import re

from src.export_docx import md_to_docx
from src.agent_graph import run_agent
from src import extractor, vision
from src.custom import auto_rotation, parse_pages_spec, run_custom
from src.table_extractor import extract_table, render_page
from src.providers import get_provider

UPLOAD_DIR = Path("data/uploads")
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

st.set_page_config(page_title="Datasheet Agent", layout="wide")
st.title("Агент вилучення даних з технічної документації")
st.sidebar.caption(f"Провайдер: {os.getenv('PROVIDER', 'gemini')}")
st.sidebar.caption(f"Модель: {get_provider().model_name()}")

def cache_info():
    """Кількість файлів і розмір кешу розбору та перелік документів у ньому."""
    root = Path("data/parsed")
    if not root.exists():
        return 0, 0, {}
    files = [f for f in root.rglob("*") if f.is_file()]
    size = sum(f.stat().st_size for f in files)
    docs = {}
    for item in sorted(root.glob("*")):
        docs[item.name] = len(list(item.glob("p*.json"))) if item.is_dir() else None
    return len(files), size, docs


def clear_cache() -> tuple[int, int]:
    """Видаляє вміст data/parsed (папку лишає). Повертає (файлів, байтів) до очищення."""
    n_files, n_bytes, _ = cache_info()
    for item in Path("data/parsed").glob("*"):
        if item.is_dir():
            shutil.rmtree(item, ignore_errors=True)
        else:
            item.unlink(missing_ok=True)
    return n_files, n_bytes


ROT_OPTIONS = ["авто", "0", "90", "180", "270"]
S = st.session_state
for key in ("params", "custom", "table"):
    S.setdefault(key, {})

if S.get("cache_msg"):
    st.sidebar.success(S.pop("cache_msg"))
n_files, n_bytes, cached = cache_info()
st.sidebar.caption(f"Кеш розбору: {n_files} файлів, {n_bytes / 1024 / 1024:.1f} МБ")
with st.sidebar.expander("Що в кеші"):
    if not cached:
        st.write("Порожньо")
    for cname, cpages in cached.items():
        st.write(f"• {cname}" + (f": {cpages} стор." if cpages else " (розбір перших сторінок)"))
if st.sidebar.button("Очистити кеш розбору"):
    removed, freed = clear_cache()
    S["cache_msg"] = f"Видалено {removed} файлів ({freed / 1024 / 1024:.1f} МБ)"
    st.rerun()


def save_upload(f) -> str:
    path = UPLOAD_DIR / f.name
    path.write_bytes(f.getbuffer())
    return str(path)


def rot_value(choice: str):
    return None if choice == "авто" else int(choice)


def safe_md(md: str) -> str:
    """Дозволяє <br> у клітинках таблиць, прибирає небезпечні HTML-теги."""
    return re.sub(r"</?(?!br\b)(?:script|style|iframe|object|embed|img|a|svg|link|meta|form|input|button)\b[^>]*>",
                  "", md, flags=re.I)


def md_to_df(md: str) -> pd.DataFrame:
    """Markdown-таблиця (одна чи кілька) -> DataFrame."""
    rows, head_width = [], 0
    for line in md.splitlines():
        line = re.sub(r"<br\s*/?>", " ", line.strip())
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip("|"))]
        if all(re.fullmatch(r":?-{3,}:?", c) for c in cells):
            if rows:
                width_now = len(rows[-1])
                if width_now == head_width:
                    rows.pop()  # повторна шапка тієї самої таблиці
                elif head_width:
                    rows.insert(-1, [])  # порожній рядок перед новою таблицею
                head_width = width_now
            continue
        rows.append(cells)
    if not rows:
        return pd.DataFrame()
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    seen, cols = {}, []
    for h in rows[0]:
        n = seen.get(h, 0)
        seen[h] = n + 1
        cols.append(h if n == 0 else f"{h}_{n + 1}")
    return pd.DataFrame(rows[1:], columns=cols)

def df_to_xlsx(df: pd.DataFrame) -> bytes:
    """Excel з межами клітинок, переносом тексту, жирним заголовком і підібраною шириною стовпців."""
    from openpyxl.styles import Alignment, Border, Font, Side
    from openpyxl.utils import get_column_letter
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Таблиця")
        ws = writer.sheets["Таблиця"]
        side = Side(style="thin")
        border = Border(left=side, right=side, top=side, bottom=side)
        for idx, col in enumerate(df.columns, start=1):
            longest = max([len(str(col))] + [len(str(v)) for v in df[col]])
            ws.column_dimensions[get_column_letter(idx)].width = min(max(longest + 2, 10), 60)
        for row in ws.iter_rows():
            for cell in row:
                cell.border = border
                cell.alignment = Alignment(wrap_text=True, vertical="top")
        for cell in ws[1]:
            cell.font = Font(bold=True)
        ws.freeze_panes = "A2"
    return buf.getvalue()


def resolve_rotation(path: str, page: int, choice: str) -> int:
    return auto_rotation(path, page) if choice == "авто" else int(choice)


def items_to_md(items: list[dict]) -> str:
    lines = ["| Пункт | Значення | Сторінка | Статус |", "| --- | --- | --- | --- |"]
    for it in items:
        value = (it["value"] or "—").replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {it['query']} | {value} {it['unit'] or ''} | "
                     f"{it['page'] or '—'} | {it['status']} |")
    return "\n".join(lines)


def page_preview(path: str, pages_spec: str, choice: str, key: str):
    """Показує сторінки з вибраним поворотом, щоб перевірити орієнтацію."""
    if not st.checkbox("Показати сторінки (перевірити поворот)", key=f"prev_{key}"):
        return
    try:
        pages = parse_pages_spec(pages_spec)[:4]
    except ValueError:
        st.warning("Вкажіть сторінки, наприклад 11-12")
        return
    if choice == "авто":
        st.caption("Обрано «авто»: нижче сторінки без повороту, "
                   "реальний поворот агент визначить під час запуску.")
    cols = st.columns(max(1, len(pages)))
    for col, p in zip(cols, pages):
        rot = 0 if choice == "авто" else int(choice)
        try:
            col.image(render_page(path, p, dpi=80, rotate_cw=rot),
                      caption=f"Сторінка {p}, поворот {rot}°", width=420)
        except Exception as e:
            col.error(f"Сторінка {p}: {e}")


files = st.file_uploader("Завантажте PDF (можна кілька)", type="pdf",
                         accept_multiple_files=True)
paths = {f.name: save_upload(f) for f in files}

tab1, tab2, tab3 = st.tabs(["Параметри (агент)", "Довільні запити", "Таблиця зі сторінки"])

# ---------------------------------------------------------------- вкладка 1
with tab1:
    st.write("Агент шукає 10 стандартних параметрів мікроконтролера (напруга, частота, "
             "пам'ять, температура, GPIO, АЦП). Сторінки він обирає сам. "
             "У полі вкажіть **точну назву чипа**, а не команду.")
    targets = {}
    for name in paths:
        targets[name] = st.text_input(f"Назва чипа для {name}", key=f"t1_{name}",
                                      placeholder="наприклад, ATmega328P")
    if st.button("Витягти параметри", disabled=not paths, key="run1"):
        S["params"] = {}
        for name, path in paths.items():
            target = targets[name].strip() or Path(name).stem
            with st.spinner(f"{name}: агент працює, це може тривати кілька хвилин..."):
                try:
                    extractor.LAST_MODEL = ""
                    res = run_agent(path, target, log=lambda m: None)
                except Exception as e:
                    S["params"][name] = {"error": str(e)}
                    continue
            entry = {"trace": res["trace"], "model": extractor.LAST_MODEL,
                     "pages": res["pages_read"], "rows": [], "json": ""}
            if res["data"] is not None:
                for fname, field in res["data"]:
                    if fname == "device_name":
                        continue
                    ev = field.evidence or ""
                    status = ("знайдено" if field.found else
                              "не підтверджено" if ev.startswith("[НЕ ПІДТВЕРДЖЕНО]")
                              else "не знайдено")
                    entry["rows"].append({
                        "Файл": name, "Параметр": fname, "Значення": field.value,
                        "Одиниця": field.unit, "Сторінка": field.page,
                        "Цитата": ev, "Статус": status})
                entry["json"] = res["data"].model_dump_json(indent=2, ensure_ascii=False)
            S["params"][name] = entry

    all_rows = []
    for name, res in S["params"].items():
        st.subheader(name)
        if "error" in res:
            st.error(res["error"])
            continue
        if res["rows"]:
            st.caption(f"Модель: {res['model']}. Прочитані сторінки: {res['pages']}")
            st.dataframe(pd.DataFrame(res["rows"]), width="stretch")
            st.download_button("Завантажити JSON", res["json"],
                               file_name=f"{Path(name).stem}.json", key=f"j1_{name}")
            all_rows += res["rows"]
        else:
            st.warning("Для цього файлу параметри не витягнуто, дивіться журнал нижче.")
        with st.expander("Журнал дій агента"):
            for line in res["trace"]:
                st.write("• " + line)
    if all_rows:
        csv = pd.DataFrame(all_rows).to_csv(index=False).encode("utf-8-sig")
        st.download_button("Завантажити все в CSV", csv, file_name="results.csv", key="csv1")

# ---------------------------------------------------------------- вкладка 2
with tab2:
    st.write("Напишіть, що шукати: **один пункт на рядок**, українською або англійською. "
             "Для великих сканів (понад 8 стор.) вкажіть сторінки.")
    queries_text = st.text_area("Що шукати", height=120, key="t2_q",
                                placeholder="operating temperature range\n"
                                            "Інтенсивність відмов для розподілу Вейбулла")
    c1, c2, c3 = st.columns(3)
    pages_text = c1.text_input("Сторінки (наприклад 11-12)", key="t2_pages")
    rot_choice2 = c2.selectbox("Поворот сканів", ROT_OPTIONS, key="t2_rot")
    use_vision = c3.checkbox("Читати зображення (краще для формул)", key="t2_vision")
    if paths and pages_text.strip():
        first = st.selectbox("Файл для перегляду сторінок", list(paths), key="t2_prev_file")
        page_preview(paths[first], pages_text, rot_choice2, "t2")

    if st.button("Знайти", disabled=not paths, key="run2"):
        queries = [q for q in queries_text.splitlines() if q.strip()]
        try:
            pages = parse_pages_spec(pages_text) if pages_text.strip() else None
        except ValueError:
            st.error("Сторінки вказано неправильно. Приклад: 11-12 або 3,5,8-9")
            queries = []
        if not queries:
            st.error("Впишіть хоча б один пункт, що шукати.")
        else:
            S["custom"] = {}
            for name, path in paths.items():
                with st.spinner(f"{name}: пошук, це може тривати кілька хвилин..."):
                    try:
                        vision.LAST_MODEL = ""
                        extractor.LAST_MODEL = ""
                        res = run_custom(path, queries, pages=pages,
                                         vision=True if use_vision else None,
                                         rotate=rot_value(rot_choice2), log=lambda m: None)
                    except Exception as e:
                        S["custom"][name] = {"error": str(e)}
                        continue
                items = [i.model_dump() for i in res["items"]]
                S["custom"][name] = {
                    "items": items, "trace": res["trace"],
                    "model": vision.LAST_MODEL or extractor.LAST_MODEL,
                    "md": items_to_md(items) if items else ""}

    for name, res in S["custom"].items():
        st.subheader(name)
        if "error" in res:
            st.error(res["error"])
            continue
        if res["md"]:
            st.caption(f"Модель: {res['model']}")
            if any(re.search(r"[\ue000-\uf8ff\ufffd]", i.get("value") or "") for i in res["items"]):
                st.warning("У тексті документа є символи, які не вдалося прочитати (зазвичай це "
                           "формули або грецькі літери в шрифті-символах). Увімкніть «Читати "
                           "зображення» і вкажіть сторінки, щоб отримати формули в записі LaTeX.")
            st.markdown(safe_md(res["md"]), unsafe_allow_html=True)
            st.download_button("Завантажити .md", res["md"],
                               file_name=f"{Path(name).stem}.md", key=f"m2_{name}")
            st.download_button(
                "Завантажити .csv",
                pd.DataFrame(res["items"]).to_csv(index=False).encode("utf-8-sig"),
                file_name=f"{Path(name).stem}.csv", key=f"c2_{name}")
        else:
            st.warning("Результатів немає, дивіться журнал нижче.")
        with st.expander("Журнал дій агента"):
            for line in res["trace"]:
                st.write("• " + line)

# ---------------------------------------------------------------- вкладка 3
with tab3:
    if not paths:
        st.info("Спершу завантажте PDF угорі сторінки.")
    else:
        st.write("Таблиця зі сторінок PDF (працює і для сканів): сторінка перетворюється "
                 "на зображення, модель повертає таблицю з формулами. "
                 "Нумерація сторінок така сама, як у переглядачі PDF.")
        name3 = st.selectbox("Файл", list(paths), key="t3_file")
        c1, c2 = st.columns(2)
        spec3 = c1.text_input("Сторінки (наприклад 11-12)", key="t3_pages")
        rot_choice3 = c2.selectbox("Поворот", ["0", "90", "180", "270", "авто"], key="t3_rot")
        if spec3.strip():
            page_preview(paths[name3], spec3, rot_choice3, "t3")

        if st.button("Витягти таблицю", key="run3"):
            try:
                pages3 = parse_pages_spec(spec3)
            except ValueError:
                pages3 = []
            if not pages3:
                st.error("Вкажіть сторінки, наприклад 11-12")
            else:
                parts = []
                try:
                    with st.spinner("Модель читає сторінки..."):
                        for i, p in enumerate(pages3):
                            rot = resolve_rotation(paths[name3], p, rot_choice3)
                            extra = "" if i == 0 else (
                                "Це продовження таблиці з попередньої сторінки: збережи "
                                "заголовки стовпців як є і не повторюй заголовок таблиці.")
                            parts.append(extract_table(paths[name3], p, rotate_cw=rot,
                                                       extra=extra))
                    S["table"] = {"md": "\n\n".join(parts), "name": name3, "spec": spec3}
                except Exception as e:
                    S["table"] = {"error": str(e)}

        res3 = S["table"]
        if "error" in res3:
            st.error(res3["error"])
        elif res3:
            st.markdown(safe_md(res3["md"]), unsafe_allow_html=True)
            base3 = f"{Path(res3['name']).stem}_p{res3['spec']}"
            st.download_button("Завантажити .md", res3["md"],
                               file_name=f"{base3}.md", key="m3")
            st.download_button("Завантажити .docx (з формулами)", md_to_docx(res3["md"]),
                               file_name=f"{base3}.docx", key="d3")
            df3 = md_to_df(res3["md"])
            if not df3.empty:
                st.download_button("Завантажити .csv",
                                   df3.to_csv(index=False).encode("utf-8-sig"),
                                   file_name=f"{base3}.csv", key="c3")
                st.download_button(
                    "Завантажити .xlsx", df_to_xlsx(df3), file_name=f"{base3}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key="x3")
            st.caption("Формули з сканів можуть містити помилки, звіряйте їх із сторінкою.")