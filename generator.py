"""Email subject and body generation using Anthropic API."""

import os
import anthropic


def generate_message(company_name: str, industry: str, summary: str) -> tuple[str, str]:
    """Return (subject, body) for a contact email to the given company."""
    my_name = os.getenv("MY_NAME", "")
    my_company = os.getenv("MY_COMPANY", "")

    client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
    message = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1024,
        messages=[
            {
                "role": "user",
                "content": (
                    f"以下の企業に送る営業メールの件名と本文を生成してください。\n\n"
                    f"企業名：{company_name}\n"
                    f"業種：{industry}\n"
                    f"企業概要：{summary}\n"
                    f"送信者名：{my_name}\n"
                    f"送信者会社名：{my_company}\n\n"
                    "出力形式（必ずこの形式で）:\n"
                    "件名: <件名テキスト>\n"
                    "本文:\n<本文テキスト>"
                ),
            }
        ],
    )

    raw = message.content[0].text
    subject, body = _parse_response(raw)
    return subject, body


def _parse_response(raw: str) -> tuple[str, str]:
    subject = ""
    body = ""
    lines = raw.splitlines()
    body_lines = []
    in_body = False
    for line in lines:
        if line.startswith("件名:") or line.startswith("件名："):
            subject = line.split(":", 1)[-1].split("：", 1)[-1].strip()
        elif line.startswith("本文:") or line.startswith("本文："):
            in_body = True
        elif in_body:
            body_lines.append(line)
    body = "\n".join(body_lines).strip()
    return subject, body
