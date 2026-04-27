import json
import re


class LLMJSONError(ValueError):
    pass


def parse_llm_json(raw: str) -> dict:
    """
    Parse JSON returned by an LLM.
    Strips code fences and falls back to the first JSON object if needed.
    """
    if not raw or not raw.strip():
        raise LLMJSONError("LLM returned empty output")

    text = raw.strip()

    # Remove markdown code fences if present.
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*", "", text)
        text = re.sub(r"```$", "", text)
        text = text.strip()

    # Try direct parse first.
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Try to extract the first JSON object.
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            pass

    raise LLMJSONError(f"Failed to parse JSON from LLM output:\n{text}")
