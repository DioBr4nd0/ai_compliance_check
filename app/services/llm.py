import json
import re
from typing import Any

import httpx


OLLAMA_URL = "http://localhost:11434"
MODEL = "llama3.2:3b"


async def call_ollama(prompt: str) -> str:
    """Send prompt to Ollama, return raw text response."""
    print(f"\n[LLM] Sending prompt ({len(prompt)} chars) to {MODEL}")

    async with httpx.AsyncClient(timeout=300) as client:
        resp = await client.post(
            f"{OLLAMA_URL}/api/generate",
            json={
                "model": MODEL,
                "prompt": prompt,
                "stream": False,
                "options": {
                    "temperature": 0.05,
                    "num_predict": 4096,
                    "top_p": 0.9,
                },
            },
        )
        resp.raise_for_status()
        body = resp.json()
        text = body.get("response", "")
        print(f"[LLM] Got response ({len(text)} chars)")
        print(f"[LLM] Response preview: {text[:400]}...")
        return text


def extract_json(text: str) -> dict[str, Any]:
    """Pull JSON from LLM response with truncation repair."""
    text = text.strip()

    # Strip markdown fences
    if text.startswith("```json"):
        text = text[7:]
    if text.startswith("```"):
        text = text[3:]
    if text.endswith("```"):
        text = text[:-3]
    text = text.strip()

    # Direct parse
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Find outermost braces with proper matching
    start = text.find("{")
    if start == -1:
        raise ValueError(f"No JSON found: {text[:200]}")

    depth = 0
    in_string = False
    escape = False
    end = -1

    for i in range(start, len(text)):
        c = text[i]
        if escape:
            escape = False
            continue
        if c == '\\':
            escape = True
            continue
        if c == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0:
                end = i
                break

    if end != -1:
        try:
            return json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            pass

    # Truncated response — try repair
    print(f"[LLM] JSON appears truncated, attempting repair...")
    fragment = text[start:]

    # Find last complete finding object
    last_brace = fragment.rfind("}")
    if last_brace > 0:
        # Try progressively shorter substrings
        for cutoff in range(last_brace, max(0, last_brace - 500), -1):
            if fragment[cutoff] == '}':
                attempt = fragment[:cutoff + 1]
                # Close any open arrays and objects
                open_b = attempt.count('[') - attempt.count(']')
                open_c = attempt.count('{') - attempt.count('}')
                attempt += ']' * max(0, open_b) + '}' * max(0, open_c)
                try:
                    return json.loads(attempt)
                except json.JSONDecodeError:
                    continue

    raise ValueError(f"Could not parse JSON: {text[:300]}")