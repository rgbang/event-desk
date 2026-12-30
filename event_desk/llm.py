"""One place for the model name and the OpenRouter connection."""
import os
from pathlib import Path

from dotenv import dotenv_values
from openai import OpenAI

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def setting(name, default=None):
    """Use the project's .env file first, then the computer's own settings."""
    # utf-8-sig also accepts files saved by Windows Notepad
    return dotenv_values(ENV_FILE, encoding="utf-8-sig").get(name) or os.getenv(name) or default


MODEL = setting("EVENT_DESK_MODEL", "deepseek/deepseek-v4.1-flash")


# In a live test one reply ran on to 61,327 tokens. Normal answers used about 2,100 at most.
MAX_REPLY_TOKENS = 4000


class MissingKey(RuntimeError):
    pass


def make_client():
    key = setting("OPENROUTER_API_KEY")
    if not key:
        raise MissingKey("OPENROUTER_API_KEY is not set, so the AI model cannot be called. Add it to the .env file.")
    return OpenAI(base_url="https://openrouter.ai/api/v1", api_key=key, timeout=60, max_retries=2)


def ask(client, label, max_tokens=MAX_REPLY_TOKENS, **kwargs):
    """Call the model and print why it stopped and the tokens used.

    A reply that hits the token cap is asked for once more. If that is cut short too,
    the caller sees finish_reason "length" and reports it.
    """
    for attempt in (1, 2):
        reply = client.chat.completions.create(model=MODEL, max_tokens=max_tokens, **kwargs)
        if not reply.choices:
            raise RuntimeError("The model returned no answer.")
        usage, choice = reply.usage, reply.choices[0]
        print(f"[{label}] stop_reason={choice.finish_reason} "
              f"tokens_in={getattr(usage, 'prompt_tokens', '?')} "
              f"tokens_out={getattr(usage, 'completion_tokens', '?')}")
        if choice.finish_reason != "length":
            break
        if attempt == 1:
            print(f"[{label}] the reply hit the {max_tokens} token cap, asking once more")
    return choice
