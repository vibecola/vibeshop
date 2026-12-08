from scripts.swap_company_product_images import _UPDATE_SQL


def test_update_query_types_sort_order_parameters_as_integers():
    assert '$5::integer' in _UPDATE_SQL
    assert '$3::integer' in _UPDATE_SQL
