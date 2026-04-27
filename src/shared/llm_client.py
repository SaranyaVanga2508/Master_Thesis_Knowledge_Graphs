import base64
import os
from dotenv import load_dotenv

try:
    import google.generativeai as genai
except ImportError:  # pragma: no cover - optional provider dependency.
    genai = None

try:
    from openai import OpenAI
except ImportError:  # pragma: no cover - optional provider dependency.
    OpenAI = None


load_dotenv()

# Cache per model_name across calls.
_MODELS = {}
_OPENAI_CLIENT = None


def _normalize_provider(value: str | None) -> str:
    normalized = (value or "gemini").strip().lower()
    if normalized == "google":
        return "gemini"
    return normalized


def _get_provider() -> str:
    return _normalize_provider(os.getenv("LLM_PROVIDER", "Gemini"))


def _get_text_model() -> str:
    return os.getenv("LLM_TEXT_MODEL", "").strip()


def _get_vision_model() -> str:
    return os.getenv("LLM_VISION_MODEL", "").strip()


def _get_gemini_model_name() -> str:
    return _get_text_model() or os.getenv("GEMINI_TEXT_MODEL", "gemini-2.5-pro")


def _get_openai_text_model() -> str:
    return _get_text_model() or os.getenv("OPENAI_TEXT_MODEL", "gpt-4o-mini")


def _get_openai_vision_model() -> str:
    return _get_vision_model() or os.getenv("OPENAI_VISION_MODEL", "gpt-4o-mini")


def _get_gemini_vision_model() -> str:
    return _get_vision_model() or os.getenv("GEMINI_VISION_MODEL", "gemini-2.5-pro")


def _get_gemini_model(model_name: str):
    global _MODELS

    if genai is None:
        raise RuntimeError(
            "google-generativeai is not installed. Install it to use Gemini."
        )

    api_key = os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY is missing. Please set it in your .env file.")

    if model_name not in _MODELS:
        genai.configure(api_key=api_key)
        _MODELS[model_name] = genai.GenerativeModel(
            model_name=model_name,
            generation_config={"temperature": 0},
        )

    return _MODELS[model_name]


def _get_openai_client():
    global _OPENAI_CLIENT

    if _OPENAI_CLIENT is not None:
        return _OPENAI_CLIENT

    if OpenAI is None:
        raise RuntimeError("openai is not installed. Install it to use OpenAI.")

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is missing. Please set it in your .env file.")

    _OPENAI_CLIENT = OpenAI(api_key=api_key)
    return _OPENAI_CLIENT


def call_llm(prompt: str, model_name: str | None = None) -> str:
    """Call the configured LLM provider with a text prompt."""
    provider = _get_provider()

    if provider == "gemini":
        resolved_model = model_name or _get_gemini_vision_model()
        resp = _get_gemini_model(resolved_model).generate_content(prompt)
        text = getattr(resp, "text", None)
    elif provider == "openai":
        resolved_model = model_name or _get_openai_text_model()
        client = _get_openai_client()
        resp = client.chat.completions.create(
            model=resolved_model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
        )
        text = resp.choices[0].message.content if resp.choices else None
    else:
        raise RuntimeError(
            f"Unsupported LLM_PROVIDER: {provider}. Expected 'Gemini' or 'OpenAI'."
        )

    if not text:
        raise RuntimeError("LLM returned no text.")
    return text.strip()


def call_vlm(
    prompt: str,
    image_bytes: bytes,
    mime_type: str,
    model_name: str | None = None,
) -> str:
    """Call the configured vision-capable model for image + text prompts."""
    provider = _get_provider()

    if provider == "gemini":
        resolved_model = model_name or _get_gemini_model_name()
        resp = _get_gemini_model(resolved_model).generate_content(
            [
                prompt,
                {
                    "mime_type": mime_type,
                    "data": image_bytes,
                },
            ]
        )
        text = getattr(resp, "text", None)
    elif provider == "openai":
        resolved_model = model_name or _get_openai_vision_model()
        client = _get_openai_client()
        data_url = (
            f"data:{mime_type};base64,"
            f"{base64.b64encode(image_bytes).decode('ascii')}"
        )
        resp = client.chat.completions.create(
            model=resolved_model,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                }
            ],
            temperature=0,
        )
        text = resp.choices[0].message.content if resp.choices else None
    else:
        raise RuntimeError(
            f"Unsupported LLM_PROVIDER: {provider}. Expected 'Gemini' or 'OpenAI'."
        )

    if not text:
        raise RuntimeError("VLM returned no text.")
    return text.strip()
