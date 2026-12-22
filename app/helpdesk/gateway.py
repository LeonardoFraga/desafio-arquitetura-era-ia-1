from openai import OpenAI

from .ports import LanguageModel


class Gateway(LanguageModel):
    def __init__(self, base_url: str, api_key: str):
        # Quem repete é o gateway. O prazo fica abaixo dos 30 s da borda.
        self._client = OpenAI(base_url=base_url, api_key=api_key, timeout=25, max_retries=0)

    def generate(self, capability: str, message: str) -> str:
        response = self._client.chat.completions.create(
            model=capability,
            messages=[{"role": "user", "content": message}],
        )
        return response.choices[0].message.content
