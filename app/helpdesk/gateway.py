import asyncio

from openai import APIConnectionError, APIStatusError, AsyncOpenAI

from .ports import LanguageModel, ModelUnavailable


class Gateway(LanguageModel):
    def __init__(self, base_url: str, api_key: str):
        # Quem repete é o gateway.
        self._client = AsyncOpenAI(base_url=base_url, api_key=api_key, max_retries=0)

    async def generate(self, capability: str, message: str, deadline: float) -> str:
        try:
            # O timeout do cliente mede silêncio entre bytes, não a duração total.
            async with asyncio.timeout(deadline):
                response = await self._client.chat.completions.create(
                    model=capability,
                    messages=[{"role": "user", "content": message}],
                )
        except (TimeoutError, APIConnectionError) as error:
            raise ModelUnavailable from error
        except APIStatusError as error:
            if error.status_code >= 500 or error.status_code in (408, 429):
                raise ModelUnavailable from error
            raise
        return response.choices[0].message.content
