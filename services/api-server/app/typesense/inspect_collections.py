"""
Просмотр структуры всех коллекций Typesense.

Запуск: uv run python -m app.typesense.inspect_collections
"""
from app.typesense.client import get_typesense_client


def main() -> None:
    client = get_typesense_client()

    collections = client.collections.retrieve()

    if not collections:
        print("Коллекций не найдено.")
        return

    print(f"Найдено коллекций: {len(collections)}\n")
    print("=" * 60)

    for col in collections:
        name = col.get("name", "?")
        num_docs = col.get("num_documents", 0)
        created_at = col.get("created_at", "?")
        fields = col.get("fields", [])

        print(f"\n📦 Коллекция: {name}")
        print(f"   Документов : {num_docs}")
        print(f"   Создана    : {created_at}")
        print(f"   Полей      : {len(fields)}")
        print()

        if fields:
            # Заголовок таблицы
            print(f"   {'Поле':<30} {'Тип':<20} {'Facet':<8} {'Optional'}")
            print(f"   {'-'*30} {'-'*20} {'-'*8} {'-'*8}")
            for f in fields:
                fname    = f.get("name", "?")
                ftype    = f.get("type", "?")
                facet    = "✓" if f.get("facet") else ""
                optional = "✓" if f.get("optional") else ""
                print(f"   {fname:<30} {ftype:<20} {facet:<8} {optional}")

        # Поиск по умолчанию
        default_sorting = col.get("default_sorting_field", "")
        if default_sorting:
            print(f"\n   default_sorting_field: {default_sorting}")

        print("\n" + "=" * 60)


if __name__ == "__main__":
    main()
