from types import SimpleNamespace

from shared.llm_client import call_llm


def get_llm():
    """Return an adapter with a Gemini-like generate_content interface."""

    class _LLMAdapter:
        def generate_content(self, content):
            prompt = _coerce_prompt(content)
            text = call_llm(prompt)
            return SimpleNamespace(text=text)

    return _LLMAdapter()


def _coerce_prompt(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                if "parts" in item:
                    parts.extend(str(part) for part in item["parts"])
                elif "content" in item:
                    parts.append(str(item["content"]))
                else:
                    parts.append(str(item))
            else:
                parts.append(str(item))
        return "\n".join(parts)
    return str(content)
