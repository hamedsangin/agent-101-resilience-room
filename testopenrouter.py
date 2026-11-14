#!/usr/bin/env python3
"""
Test script to verify OpenRouter connectivity and Gemini Flash integration.
Reads API key from .env (supports openrouterAPIKey / OPENROUTER_API_KEY).
"""
import asyncio
import json
import sys
from pathlib import Path

# Ensure project root is on sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from backend.config import (
    OPENROUTER_API_KEY,
    OPENROUTER_BASE_URL,
    OPENROUTER_MAX_TOKENS,
    OPENROUTER_MODEL,
)
from backend.llm import call_llm, call_llm_async


async def run_async_test():
    print("\n[Test 3] Testing Async API call (call_llm_async)...")
    res = await call_llm_async(
        prompt="List 3 key civil protection priorities during an urban heatwave in Bolzano as a bulleted list.",
        system_prompt="You are a sovereign urban resilience assistant.",
        max_tokens=300,
    )
    print(f"[SUCCESS Async] Response in {res.latency_ms} ms (tokens in: {res.tokens_in}, out: {res.tokens_out}):")
    for line in res.content.strip().splitlines()[:5]:
        print(f"  {line}")


def main():
    print("=" * 65)
    print("Resilience Room: OpenRouter & Gemini Flash Connectivity Test")
    print("=" * 65)

    if not OPENROUTER_API_KEY:
        print("[ERROR] No OpenRouter API key found.")
        print("Please check backend/.env or .env for openrouterAPIKey=...")
        sys.exit(1)

    masked_key = (
        OPENROUTER_API_KEY[:10] + "..." + OPENROUTER_API_KEY[-4:]
        if len(OPENROUTER_API_KEY) > 14
        else "***"
    )
    print(f"API Key Detected:   {masked_key}")
    print(f"Base URL:           {OPENROUTER_BASE_URL}")
    print(f"Configured Model:   {OPENROUTER_MODEL}")
    print(f"Max Tokens Cap:     {OPENROUTER_MAX_TOKENS}")
    print("-" * 65)

    # Test 1: Basic completion test
    print("\n[Test 1] Sending basic ping to Gemini Flash...")
    try:
        res = call_llm(
            prompt="Respond in exactly one sentence: Are you online and ready for the Bolzano Resilience Room hackathon?",
            system_prompt="You are an urban resilience AI assistant for the City of Bolzano/Bozen.",
            max_tokens=150,
        )
        print("[SUCCESS] Response received!")
        print(f"  Model used: {res.model}")
        print(f"  Latency:    {res.latency_ms} ms")
        print(f"  Tokens in:  {res.tokens_in}, Tokens out: {res.tokens_out}")
        if res.cost_usd is not None:
            print(f"  Cost (USD): ${res.cost_usd:.7f}")
        print(f"  Content:    {res.content.strip()}")
    except Exception as e:
        print(f"[FAILED] Error calling OpenRouter: {e}")
        sys.exit(1)

    # Test 2: Structured JSON Mode (Required by Resilience Room agents)
    print("\n[Test 2] Testing JSON Mode output...")
    json_prompt = (
        "Return a JSON object with keys: 'status', 'city', 'department_readiness'. "
        "Set city to 'Bolzano/Bozen', status to 'ready', and department_readiness to a list of "
        "['mobility', 'health', 'operations']."
    )
    try:
        json_res = call_llm(
            prompt=json_prompt,
            json_mode=True,
            temperature=0.0,
            max_tokens=250,
        )
        parsed = json.loads(json_res.content)
        print("[SUCCESS] Valid JSON received from model:")
        print(json.dumps(parsed, indent=2))
        assert parsed.get("city") == "Bolzano/Bozen"
        assert "mobility" in parsed.get("department_readiness", [])
    except Exception as e:
        print(f"[FAILED JSON Mode] {e}")
        sys.exit(1)

    # Test 3: Async execution
    asyncio.run(run_async_test())

    print("\n" + "=" * 65)
    print("ALL OPENROUTER & GEMINI FLASH TESTS PASSED SUCCESSFULLY!")
    print("=" * 65)


if __name__ == "__main__":
    main()
