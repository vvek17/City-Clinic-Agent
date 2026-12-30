"""Extract facts from the masked prompt prepared by Conversation."""
import os

from openai import OpenAI, OpenAIError

from .extraction_schema import TurnExtraction
from .prompt_builder import Prompt

MODEL = "gpt-6-luna"


def extract_turn(prompt: Prompt) -> TurnExtraction:
    """Make one attempt. Conversation handles the retry and safe fallback."""
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is missing.")

    try:
        # Disable SDK retries so each attempt makes only one request.
        with OpenAI(api_key=api_key, max_retries=0) as client:
            response = client.responses.parse(
                model=MODEL,
                input=[
                    {"role": "developer", "content": prompt.developer_message},
                    {"role": "user", "content": prompt.user_message},
                ],
                text_format=TurnExtraction,
                store=False,
                timeout=8.0,
            )
    except OpenAIError as error:
        # Conversation catches RuntimeError, including SDK timeouts wrapped here.
        raise RuntimeError("OpenAI extraction failed.") from error

    if response.status != "completed" or response.output_parsed is None:
        raise RuntimeError("No complete extraction was returned.")
    return response.output_parsed
