"""Замер раскладки по полкам нейросетью против нынешней подсказки по словам.

Только чтение: дерево — публичной ручкой каталога, товары — публичным ключом
поиска, как в scripts/measure_category_suggestions.py. К базе прода скрипт не
ходит и ничего не пишет; единственный внешний расход — запросы к модели.

Сценарии и деление выборки взяты у того же скрипта, чтобы числа можно было
сравнивать:

* **перекрёстный** — товары компании угадываются по товарам других компаний;
* **своя половина** — компания уже разложила чётные свои товары, проверяем
  нечётные.

На одной и той же проверяемой выборке считаются обе стороны: модель и
подсказка по словам с выкаченными порогами. Точность — доля верных среди
ответов, покрытие — доля товаров, по которым вообще дан ответ; молчание
дешевле уверенной ошибки, поэтому модели разрешено отвечать null.

Запуск: uv run python -m scripts.measure_llm_category_suggestions [--sample 120]
"""

import argparse
import asyncio
import json
import re
from collections import defaultdict

import httpx

from app.clients.gptunnel import GptunnelError, chat_completion
from app.services import category_suggestions as cs
from scripts.measure_category_suggestions import (
    BRANCHES,
    MODES,
    UA,
    _rate,
    _splits,
    fetch_docs,
    leaves_under,
)

EXAMPLES_PER_LEAF = 3
SYSTEM = (
    "Ты раскладываешь товары строительного маркетплейса по полкам каталога. "
    "Отвечай только JSON-массивом, без пояснений."
)


def _prompt(leaves: dict[int, str], examples: dict[int, list[str]], names: list[str]) -> str:
    lines = ["Полки каталога:"]
    for leaf_id, name in sorted(leaves.items(), key=lambda kv: kv[1]):
        sample = examples.get(leaf_id, [])
        hint = f" (например: {'; '.join(sample)})" if sample else ""
        lines.append(f"{leaf_id} — {name}{hint}")
    lines.append("")
    lines.append("Товары:")
    for n, name in enumerate(names, 1):
        lines.append(f"{n}. {name}")
    lines.append("")
    lines.append(
        'Верни массив вида [{"n": 1, "leaf": 67}, {"n": 2, "leaf": null}]. '
        "leaf — id полки из списка выше. Если товар не подходит ни одной полке "
        "или ты не уверен, ставь null: молчание лучше неверной полки."
    )
    return "\n".join(lines)


def _parse(answer: str, count: int, leaves: dict[int, str]) -> dict[int, int]:
    """Номер товара → id полки. Чужие и битые ответы отбрасываются молча."""
    match = re.search(r"\[.*\]", answer, re.S)
    if not match:
        return {}
    try:
        rows = json.loads(match.group(0))
    except ValueError:
        return {}
    picked: dict[int, int] = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        n, leaf = row.get("n"), row.get("leaf")
        if isinstance(n, int) and 1 <= n <= count and isinstance(leaf, int) and leaf in leaves:
            picked[n] = leaf
    return picked


async def _ask(leaves: dict[int, str], examples: dict[int, list[str]], names: list[str]) -> dict[int, int]:
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": _prompt(leaves, examples, names)},
    ]
    try:
        answer = await chat_completion(messages)
    except GptunnelError as exc:
        print(f"  модель не ответила: {exc}")
        return {}
    return _parse(answer, len(names), leaves)


def _examples(train: list[tuple[int, str]]) -> dict[int, list[str]]:
    found: dict[int, list[str]] = defaultdict(list)
    for leaf_id, name in train:
        if len(found[leaf_id]) < EXAMPLES_PER_LEAF:
            found[leaf_id].append(name)
    return found


def measure(leaves: dict[int, str], docs: list[dict], mode: str, sample: int, batch: int) -> dict[str, list[int]]:
    """{'модель'|'слова': [ответил, верно, проверено]} на одной выборке."""
    labeled = [doc for doc in docs if doc["category_id"] in leaves]
    totals = {"модель": [0, 0, 0], "слова": [0, 0, 0]}
    splits = [(train, test) for train, test in _splits(labeled, mode) if train and test]
    if not splits:
        return totals
    # Бюджет делится между компаниями, а внутри компании товары берутся с шагом:
    # подряд идут однородные пачки одного поставщика (314 наклеек в одном листе),
    # и первые N из них угадывает кто угодно.
    quota = max(1, sample // len(splits))

    for train, test in splits:
        step = max(1, len(test) // quota)
        test = test[::step][:quota]
        examples = _examples(train)
        knowledge = cs.build_knowledge(leaves, train)

        for start in range(0, len(test), batch):
            chunk = test[start : start + batch]
            names = [doc["name"] for doc in chunk]
            picked = asyncio.run(_ask(leaves, examples, names))
            for n, doc in enumerate(chunk, 1):
                totals["модель"][2] += 1
                leaf = picked.get(n)
                if leaf is not None:
                    totals["модель"][0] += 1
                    totals["модель"][1] += leaf == doc["category_id"]

            for doc, suggestion in zip(chunk, cs.suggest_all(knowledge, names)):
                totals["слова"][2] += 1
                if suggestion is not None:
                    totals["слова"][0] += 1
                    totals["слова"][1] += suggestion.category_id == doc["category_id"]
            print(f"    {len(chunk)} товаров: модель {totals['модель'][1]}/{totals['модель'][0]}, "
                  f"слова {totals['слова'][1]}/{totals['слова'][0]}")
    return totals


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="https://erablaga.ru")
    parser.add_argument("--sample", type=int, default=120, help="товаров на ветку и сценарий")
    parser.add_argument("--batch", type=int, default=25, help="товаров в одном запросе к модели")
    parser.add_argument("--branches", default="", help="id веток через запятую; по умолчанию все три")
    args = parser.parse_args()
    base = args.base.rstrip("/")
    branches = (
        {int(x): BRANCHES.get(int(x), str(x)) for x in args.branches.split(",") if x.strip()}
        if args.branches
        else BRANCHES
    )

    combined: dict[str, dict[str, list[int]]] = {
        mode: {"модель": [0, 0, 0], "слова": [0, 0, 0]} for mode in MODES
    }
    with httpx.Client(timeout=30, headers=UA) as client:
        tree = client.get(f"{base}/api/categories").json()
        key = client.get(f"{base}/api/search/key").json()
        node = key["node_url"].rstrip("/")

        for root_id, title in branches.items():
            leaves = leaves_under(tree, root_id)
            docs = fetch_docs(client, node, key["key"], root_id)
            print(f"\n{title}: {len(leaves)} полок, {len(docs)} товаров в поиске")
            for mode in MODES:
                print(f"  сценарий «{mode}»")
                totals = measure(leaves, docs, mode, args.sample, args.batch)
                for who, (answered, correct, checked) in totals.items():
                    precision, coverage = _rate(answered, correct, checked)
                    print(f"  {title} / {mode} / {who}: точность {precision:.1%} "
                          f"покрытие {coverage:.1%} (ответов {answered} из {checked})")
                    for i in range(3):
                        combined[mode][who][i] += totals[who][i]

    print("\nитог по всем веткам:")
    for mode in MODES:
        for who in ("модель", "слова"):
            precision, coverage = _rate(*combined[mode][who])
            print(f"  {mode:<15} {who:<7} точность {precision:.1%} покрытие {coverage:.1%} "
                  f"(ответов {combined[mode][who][0]} из {combined[mode][who][2]})")


if __name__ == "__main__":
    main()
