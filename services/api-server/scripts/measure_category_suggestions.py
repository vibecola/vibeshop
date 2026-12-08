"""Замер подсказки полки по названию (services/category_suggestions.py).

Только чтение: дерево — публичной ручкой каталога, товары — публичным ключом
поиска. Два сценария, и порог выбирается по второму:

* **перекрёстный** — товары компании угадываются только по товарам других
  компаний. Так выглядит поставщик, чьих товаров в каталоге ещё нет. В 2026-09
  почти каждый лист держит одна компания, поэтому здесь подсказка чаще молчит;
* **своя половина разложена** — компания уже положила на полки чётные свои
  товары, подсказываем нечётные. Так фича и работает: первые товары папки
  раскладывают руками, остальные по подсказкам.

Запуск: uv run python -m scripts.measure_category_suggestions [--base https://erablaga.ru]
"""

import argparse
import time
from collections import defaultdict

import httpx

from app.services import category_suggestions as cs

BRANCHES = {8: "Декор", 7: "Освещение", 1: "Ремонт"}
GRID_SCORE = (0.05, 0.1, 0.2, 0.3)
GRID_MARGIN = (1.5, 2.0, 3.0)
TARGET_PRECISION = 0.95
MODES = ("перекрёстный", "своя половина")
GATE_MODE = "своя половина"
UA = {"User-Agent": "buildshop-tree-pass/1.0"}


def _index(nodes: list[dict], found: dict[int, dict]) -> None:
    for node in nodes:
        found[node["id"]] = node
        _index(node.get("subcategories") or [], found)


def leaves_under(tree: list[dict], root_id: int) -> dict[int, str]:
    by_id: dict[int, dict] = {}
    _index(tree, by_id)
    leaves: dict[int, str] = {}
    stack = [by_id[root_id]]
    while stack:
        node = stack.pop()
        kids = node.get("subcategories") or []
        if kids:
            stack.extend(kids)
        elif node["id"] != root_id:
            leaves[node["id"]] = node["name"]
    return leaves


def fetch_docs(client: httpx.Client, node: str, key: str, root_id: int) -> list[dict]:
    docs: list[dict] = []
    page = 1
    while True:
        resp = client.get(
            f"{node}/collections/products/documents/search",
            headers={**UA, "X-TYPESENSE-API-KEY": key},
            params={
                "q": "*",
                "query_by": "name",
                "per_page": 250,
                "page": page,
                "filter_by": f"category_ids:=[{root_id}]",
                "include_fields": "id,name,category_id,company_id",
            },
        )
        resp.raise_for_status()
        hits = [hit["document"] for hit in resp.json()["hits"]]
        docs.extend(hits)
        if len(hits) < 250:
            return docs
        page += 1
        time.sleep(0.1)


def _splits(labeled: list[dict], mode: str) -> list[tuple[list[tuple[int, str]], list[dict]]]:
    """(знание, проверяемые товары) на каждую компанию."""
    by_company: dict[int, list[dict]] = defaultdict(list)
    for doc in labeled:
        by_company[doc["company_id"]].append(doc)
    splits = []
    for company, own in by_company.items():
        train = [(doc["category_id"], doc["name"]) for doc in labeled if doc["company_id"] != company]
        if mode == "перекрёстный":
            test = own
        else:
            train += [(doc["category_id"], doc["name"]) for doc in own[::2]]
            test = own[1::2]
        splits.append((train, test))
    return splits


def evaluate(leaves: dict[int, str], docs: list[dict], mode: str) -> dict[tuple[float, float], tuple[int, int, int]]:
    """(порог, отрыв) → (ответил, верно, проверено)."""
    labeled = [doc for doc in docs if doc["category_id"] in leaves]
    prepared = [(cs.build_knowledge(leaves, train), test) for train, test in _splits(labeled, mode)]

    results = {}
    for score in GRID_SCORE:
        for margin in GRID_MARGIN:
            cs.MIN_SCORE, cs.MIN_MARGIN = score, margin
            answered = correct = checked = 0
            for knowledge, test in prepared:
                checked += len(test)
                for doc, suggestion in zip(test, cs.suggest_all(knowledge, [d["name"] for d in test])):
                    if suggestion is not None:
                        answered += 1
                        correct += suggestion.category_id == doc["category_id"]
            results[(score, margin)] = (answered, correct, checked)
    return results


def _rate(answered: int, correct: int, checked: int) -> tuple[float, float]:
    return (correct / answered if answered else 0.0, answered / checked if checked else 0.0)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="https://erablaga.ru")
    base = parser.parse_args().base.rstrip("/")

    combined: dict[str, dict[tuple[float, float], list[int]]] = {
        mode: defaultdict(lambda: [0, 0, 0]) for mode in MODES
    }
    with httpx.Client(timeout=30, headers=UA) as client:
        tree = client.get(f"{base}/api/categories").json()
        key = client.get(f"{base}/api/search/key").json()
        node = key["node_url"].rstrip("/")

        print("ветка        сценарий        порог  отрыв  ответил  верно  точность  покрытие")
        for root_id, title in BRANCHES.items():
            leaves = leaves_under(tree, root_id)
            docs = fetch_docs(client, node, key["key"], root_id)
            for mode in MODES:
                for pair, (answered, correct, checked) in evaluate(leaves, docs, mode).items():
                    bucket = combined[mode][pair]
                    bucket[0] += answered
                    bucket[1] += correct
                    bucket[2] += checked
                    precision, coverage = _rate(answered, correct, checked)
                    print(f"{title:<12} {mode:<15} {pair[0]:<6} {pair[1]:<6} {answered:<8} {correct:<6} "
                          f"{precision:<9.1%} {coverage:.1%}")

    print("\nвсе три ветки:")
    passing = []
    for pair in sorted(combined[GATE_MODE]):
        gate_precision, gate_coverage = _rate(*combined[GATE_MODE][pair])
        cross_precision, cross_coverage = _rate(*combined["перекрёстный"][pair])
        mark = "  ← годится" if gate_precision >= TARGET_PRECISION else ""
        print(f"порог {pair[0]:<5} отрыв {pair[1]:<4} "
              f"своя половина: точность {gate_precision:.1%} покрытие {gate_coverage:.1%} | "
              f"перекрёстный: точность {cross_precision:.1%} покрытие {cross_coverage:.1%}{mark}")
        if gate_precision >= TARGET_PRECISION:
            passing.append((gate_coverage, cross_precision, -pair[0], -pair[1], pair))
    if passing:
        score, margin = max(passing)[-1]
        print(f"\nвыбор: MIN_SCORE = {score}, MIN_MARGIN = {margin} "
              f"(наибольшее покрытие при точности ≥95% в сценарии «{GATE_MODE}»)")
    else:
        print(f"\nни одна пара не дала 95% в сценарии «{GATE_MODE}»: подсказку в этом виде выкатывать нельзя")


if __name__ == "__main__":
    main()
