"""Полный путь категории «корень / … / лист» по плоскому списку строк.

Одно место на ручку дерева для сопоставления и на раскладку: второй обход дерева
рядом со своими правилами про циклы — будущее расхождение подписей.
"""

from collections.abc import Mapping


def category_paths(rows: list[Mapping]) -> dict[int, str]:
    by_id = {row["id"]: row for row in rows}
    result: dict[int, str] = {}
    for row in rows:
        segments: list[str] = []
        seen: set[int] = set()
        node = row
        # Защита от цикла в parent_id: не зацикливаемся на битых данных.
        while node is not None and node["id"] not in seen:
            seen.add(node["id"])
            segments.append(node["name"])
            parent_id = node["parent_id"]
            node = by_id.get(parent_id) if parent_id is not None else None
        segments.reverse()
        result[row["id"]] = " / ".join(segments)
    return result
