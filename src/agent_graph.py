import operator
from typing import Annotated, Optional, TypedDict

from langgraph.graph import END, START, StateGraph

from src.agent import PARAM_FIELDS, inspect_pdf, merge, missing_fields, rank_pages
from src.doc_parser import parse_pages
from src.extractor import extract, verify_evidence
from src.schema import DatasheetData


class AgentState(TypedDict, total=False):
    """Стан агента: дані, які передаються між вузлами графа."""
    pdf_path: str
    target: str
    per_round: int
    max_rounds: int
    n_pages: int
    kind: str                     # "text" або "scan"
    ranked: list[int]             # сторінки від найімовірніших
    round: int                    # номер поточного раунду
    batch: list[int]              # сторінки, які читаємо в цьому раунді
    pages_read: list[int]         # усі вже прочитані сторінки
    pages: list[dict]             # тексти сторінок поточного раунду
    fresh: Optional[DatasheetData]  # результат поточного раунду
    data: Optional[DatasheetData]   # накопичений результат
    trace: Annotated[list[str], operator.add]   # журнал дій (дописується)


# ----------------------------------------------------------------- вузли
def inspect_node(state: AgentState) -> dict:
    """Огляд документа: кількість сторінок, тип (текст чи скан), ранжування сторінок."""
    n_pages, kind, texts = inspect_pdf(state["pdf_path"])
    kind_ua = "текстовий" if kind == "text" else "скан (немає текстового шару)"
    trace = [f"Огляд: {n_pages} стор., тип документа: {kind_ua}"]
    if kind == "scan":
        trace.append("Скан: режим параметрів потребує тексту. Для таких файлів "
                     "використовується режим «Таблиця» (розпізнавання зображення).")
        return {"n_pages": n_pages, "kind": kind, "trace": trace}
    return {"n_pages": n_pages, "kind": kind, "ranked": rank_pages(texts),
            "pages_read": [], "round": 0, "trace": trace}


def plan_node(state: AgentState) -> dict:
    """План раунду: які ще не прочитані сторінки взяти."""
    rnd = state["round"] + 1
    batch = [p for p in (1, 2) if p <= state["n_pages"]] if rnd == 1 else []
    for p in state["ranked"]:
        if len(batch) >= state["per_round"]:
            break
        if p not in state["pages_read"] and p not in batch:
            batch.append(p)
    batch = sorted(batch)
    if not batch:
        return {"round": rnd, "batch": [],
                "trace": [f"Раунд {rnd}: нових сторінок для читання немає"]}
    return {"round": rnd, "batch": batch,
            "trace": [f"Раунд {rnd}: читаю сторінки {batch}"]}


def load_node(state: AgentState) -> dict:
    """Читання вибраних сторінок (Docling, кеш по сторінках)."""
    return {"pages": parse_pages(state["pdf_path"], state["batch"]),
            "pages_read": state["pages_read"] + state["batch"]}


def extract_node(state: AgentState) -> dict:
    """Витягування параметрів моделлю за схемою Pydantic (без перевірки цитат)."""
    focus = ""
    if state.get("data") is not None:
        focus = ("Особливо шукай ці параметри: "
                 + ", ".join(missing_fields(state["data"])) + ".")
    fresh = extract(state["pages"], target=state["target"], select=False,
                    focus=focus, verify=False)
    return {"fresh": fresh}


def verify_node(state: AgentState) -> dict:
    """Верифікація: цитата кожного значення має бути на вказаній сторінці."""
    return {"fresh": verify_evidence(state["fresh"], state["pages"])}


def decide_node(state: AgentState) -> dict:
    """Об'єднання з попередніми раундами й оцінка повноти."""
    data = state["fresh"] if state.get("data") is None else merge(state["data"], state["fresh"])
    miss = missing_fields(data)
    text = f"Раунд {state['round']}: знайдено {len(PARAM_FIELDS) - len(miss)} з {len(PARAM_FIELDS)}"
    if miss:
        text += f"; не знайдено: {', '.join(miss)}"
    return {"data": data, "trace": [text]}


def finish_node(state: AgentState) -> dict:
    """Завершення: підсумкове повідомлення, якщо чогось не знайдено."""
    data = state.get("data")
    if data is not None and missing_fields(data):
        return {"trace": ["Після всіх раундів частина параметрів не знайдена: "
                          "імовірно, у документі їх немає."]}
    return {"trace": []}


# ----------------------------------------------------------------- переходи
def after_inspect(state: AgentState) -> str:
    return "plan" if state["kind"] == "text" else END


def after_plan(state: AgentState) -> str:
    return "load" if state["batch"] else "finish"


def after_decide(state: AgentState) -> str:
    done = not missing_fields(state["data"]) or state["round"] >= state["max_rounds"]
    return "finish" if done else "plan"


def build_graph():
    g = StateGraph(AgentState)
    g.add_node("inspect", inspect_node)
    g.add_node("plan", plan_node)
    g.add_node("load", load_node)
    g.add_node("extract", extract_node)
    g.add_node("verify", verify_node)
    g.add_node("decide", decide_node)
    g.add_node("finish", finish_node)

    g.add_edge(START, "inspect")
    g.add_conditional_edges("inspect", after_inspect, {"plan": "plan", END: END})
    g.add_conditional_edges("plan", after_plan, {"load": "load", "finish": "finish"})
    g.add_edge("load", "extract")
    g.add_edge("extract", "verify")
    g.add_edge("verify", "decide")
    g.add_conditional_edges("decide", after_decide, {"finish": "finish", "plan": "plan"})
    g.add_edge("finish", END)
    return g.compile()


def run_agent(pdf_path: str, target: str, per_round: int = 10,
              max_rounds: int = 2, log=print) -> dict:
    graph = build_graph()
    initial = {"pdf_path": pdf_path, "target": target, "per_round": per_round,
               "max_rounds": max_rounds, "trace": []}
    final: dict = {}
    for mode, chunk in graph.stream(initial, config={"recursion_limit": 50},
                                    stream_mode=["updates", "values"]):
        if mode == "updates":
            for update in chunk.values():
                for line in (update or {}).get("trace", []):
                    log(line)
        else:
            final = chunk
    return {"data": final.get("data"), "trace": final.get("trace", []),
            "kind": final.get("kind"), "pages_read": sorted(final.get("pages_read", []))}