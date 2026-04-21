"""HP scraping and summarization using Anthropic API."""

import os
import anthropic
from playwright.sync_api import sync_playwright


def scrape_and_summarize(url: str) -> str:
    """Scrape the given URL and return a summary of the company's business."""
    try:
        text = _scrape_text(url)
    except Exception as e:
        return f"（スクレイピング失敗: {e}）"

    client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
    message = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=512,
        messages=[
            {
                "role": "user",
                "content": (
                    "以下は企業HPのテキストです。この企業がどのような事業を行っているか、"
                    "強みや特徴を含めて200字以内で要約してください。\n\n"
                    f"{text[:3000]}"
                ),
            }
        ],
    )
    return message.content[0].text


def _scrape_text(url: str) -> str:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(url, timeout=15000, wait_until="domcontentloaded")
        text = page.inner_text("body")
        browser.close()
    return text
