import asyncio
from collections.abc import AsyncIterator
from contextlib import contextmanager

from openai import APIError, APIStatusError, AsyncOpenAI

from .ports import LanguageModel, ModelUnavailable


@contextmanager
def translated_errors():
    try:
        yield
    except (TimeoutError, APIError) as error:
        status = error.status_code if isinstance(error, APIStatusError) else None
        if status is None or status >= 500 or status in (408, 429):
            raise ModelUnavailable from error
        raise


class Gateway(LanguageModel):
    def __init__(self, base_url: str, api_key: str):
        # Quem repete é o gateway.
        self._client = AsyncOpenAI(base_url=base_url, api_key=api_key, max_retries=0)

    async def generate(self, capability: str, message: str, deadline: float) -> str:
        with translated_errors():
            # O timeout do cliente mede silêncio entre bytes, não a duração total.
            async with asyncio.timeout(deadline):
                response = await self._client.chat.completions.create(
                    model=capability,
                    messages=[{"role": "user", "content": message}],
                )
        return response.choices[0].message.content

    async def stream(self, capability: str, message: str, first_text_deadline: float,
                     silence_deadline: float) -> AsyncIterator[str]:
        texts = self._texts(capability, message)
        with translated_errors():
            async with asyncio.timeout(first_text_deadline):
                text = await anext(texts, None)
        if text is None:
            raise ModelUnavailable
        while text is not None:
            yield text
            with translated_errors():
                async with asyncio.timeout(silence_deadline):
                    text = await anext(texts, None)

    async def _texts(self, capability: str, message: str) -> AsyncIterator[str]:
        response = await self._client.chat.completions.create(
            model=capability,
            messages=[{"role": "user", "content": message}],
            stream=True,
        )
        async with response:
            async for chunk in response:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
