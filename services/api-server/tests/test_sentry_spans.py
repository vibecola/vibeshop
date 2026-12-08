"""Что трасса видит в S3 без нашей помощи (NEC-589).

Boto3Integration Sentry включена по умолчанию и, как оказалось, размечает и
aioboto3: она вешается на события клиента, а не патчит синхронный
`_make_api_call`. Тест сторожит это — если обновление aioboto3 или SDK сломает
разметку, отрезки S3 в карточке загрузки фото пропадут молча.
"""

import aioboto3
import pytest
import sentry_sdk
from botocore.config import Config


class _Collect(sentry_sdk.transport.Transport):
    envelopes: list = []

    def capture_envelope(self, envelope):
        _Collect.envelopes.append(envelope)


@pytest.fixture
def sentry():
    _Collect.envelopes = []
    sentry_sdk.init(dsn="http://k@localhost/1", transport=_Collect, traces_sample_rate=1.0)
    yield
    sentry_sdk.init()


@pytest.mark.asyncio
async def test_aioboto3_calls_become_spans_out_of_the_box(sentry):
    # Настоящий запрос в закрытый порт: без заглушки, иначе botocore ответил бы
    # раньше, чем интеграция увидела запрос.
    async with aioboto3.Session().client(
        "s3", region_name="ru-central1", endpoint_url="http://127.0.0.1:9",
        aws_access_key_id="x", aws_secret_access_key="y",
        config=Config(retries={"max_attempts": 1}, connect_timeout=1),
    ) as s3:
        with sentry_sdk.start_transaction(name="t", op="test"):
            with pytest.raises(Exception):
                await s3.head_object(Bucket="b", Key="k")
    sentry_sdk.flush()

    spans = [
        span
        for env in _Collect.envelopes
        for item in env.items
        if item.type == "transaction"
        for span in item.payload.json.get("spans", [])
    ]
    assert [s["description"] for s in spans] == ["aws.s3.HeadObject"]
    assert spans[0].get("timestamp")


@pytest.mark.asyncio
async def test_image_span_is_not_opened_outside_a_trace(sentry):
    """Вне транзакции отрезок не открывается вовсе.

    Иначе он ложился бы в общую глобальную область, и две параллельные
    загрузки, выходя из `with` не в том порядке, оставляли бы там чужой
    отрезок — к нему прилипали бы заголовки трассы в сообщениях очередей.
    """
    import asyncio

    from app.clients.s3 import _traced

    async def upload(delay):
        with _traced("image.process", "process x"):
            await asyncio.sleep(delay)

    await asyncio.gather(upload(0.02), upload(0.01))
    assert sentry_sdk.get_current_span() is None

    with sentry_sdk.start_transaction(name="t", op="test"):
        with _traced("image.process", "process x") as span:
            assert span is not None and span.op == "image.process"
