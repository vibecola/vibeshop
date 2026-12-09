from catalog_importer.workers.errors import BusinessError, RetriableError


def test_retriable_error_is_exception() -> None:
    err = RetriableError("api 5xx")
    assert isinstance(err, Exception)
    assert str(err) == "api 5xx"


def test_business_error_is_exception() -> None:
    err = BusinessError("bad payload")
    assert isinstance(err, Exception)
    assert str(err) == "bad payload"


def test_errors_are_distinct() -> None:
    assert not issubclass(BusinessError, RetriableError)
    assert not issubclass(RetriableError, BusinessError)
