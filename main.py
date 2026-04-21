"""Main script for automated contact form outreach."""

import logging
import random
import sys
import time
from datetime import date
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from playwright.sync_api import Page, sync_playwright

import generator
import researcher

load_dotenv()

import os

MY_NAME = os.getenv("MY_NAME", "")
MY_EMAIL = os.getenv("MY_EMAIL", "")
MY_COMPANY = os.getenv("MY_COMPANY", "")

CSV_PATH = Path("targets/companies.csv")
DAILY_LIMIT = 50
LOG_PATH = Path("outreach.log")

logging.basicConfig(
    filename=str(LOG_PATH),
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)


# ---------------------------------------------------------------------------
# CSV helpers
# ---------------------------------------------------------------------------

def load_companies() -> pd.DataFrame:
    df = pd.read_csv(CSV_PATH, dtype=str).fillna("")
    return df


def save_companies(df: pd.DataFrame) -> None:
    df.to_csv(CSV_PATH, index=False)


def update_status(df: pd.DataFrame, idx: int, status: str, sent_date: str = "") -> None:
    df.at[idx, "status"] = status
    df.at[idx, "sent_date"] = sent_date
    save_companies(df)


# ---------------------------------------------------------------------------
# Terminal display
# ---------------------------------------------------------------------------

DIVIDER = "=" * 60


def display_preview(position: str, company_name: str, industry: str, subject: str, body: str) -> None:
    print(f"\n{DIVIDER}")
    print(f"[{position}] {company_name}（{industry}）")
    print(f"件名：{subject}")
    print(f"本文：{body}")
    print(DIVIDER)


def prompt_action() -> str:
    while True:
        choice = input("[y] 送信する / [e] 編集する / [s] スキップ > ").strip().lower()
        if choice in ("y", "e", "s"):
            return choice
        print("y / e / s のいずれかを入力してください。")


def edit_message(subject: str, body: str) -> tuple[str, str]:
    print("件名を入力してください（Enterで現在の件名を保持）：")
    new_subject = input(f"件名 [{subject}]: ").strip()
    if not new_subject:
        new_subject = subject

    print("本文を入力してください（空行を2回入力で確定）：")
    print(f"現在の本文:\n{body}\n---")
    lines = []
    blank_count = 0
    while blank_count < 2:
        line = input()
        if line == "":
            blank_count += 1
        else:
            blank_count = 0
        lines.append(line)
    new_body = "\n".join(lines).rstrip()
    if not new_body:
        new_body = body
    return new_subject, new_body


# ---------------------------------------------------------------------------
# Contact page detection
# ---------------------------------------------------------------------------

CONTACT_KEYWORDS = [
    "contact", "お問い合わせ", "問い合わせ", "inquiry", "お問合せ", "問合せ", "contact-us",
]


def find_contact_url(page: Page, base_url: str) -> str | None:
    """Try to find a contact page link from the current page."""
    anchors = page.query_selector_all("a[href]")
    for anchor in anchors:
        href = anchor.get_attribute("href") or ""
        text = (anchor.inner_text() or "").strip()
        lower_href = href.lower()
        lower_text = text.lower()
        if any(kw in lower_href or kw in lower_text for kw in CONTACT_KEYWORDS):
            if href.startswith("http"):
                return href
            elif href.startswith("/"):
                from urllib.parse import urlparse
                parsed = urlparse(base_url)
                return f"{parsed.scheme}://{parsed.netloc}{href}"
            elif href:
                return f"{base_url.rstrip('/')}/{href.lstrip('/')}"
    return None


# ---------------------------------------------------------------------------
# Form field detection helpers
# ---------------------------------------------------------------------------

_NAME_SELECTORS = [
    'input[name*="name" i]', 'input[id*="name" i]', 'input[placeholder*="氏名"]',
    'input[placeholder*="お名前"]', 'input[placeholder*="name" i]',
]
_COMPANY_SELECTORS = [
    'input[name*="company" i]', 'input[id*="company" i]', 'input[placeholder*="会社"]',
    'input[name*="corp" i]', 'input[id*="corp" i]',
]
_EMAIL_SELECTORS = [
    'input[type="email"]', 'input[name*="email" i]', 'input[id*="email" i]',
    'input[placeholder*="メール"]', 'input[placeholder*="mail" i]',
]
_SUBJECT_SELECTORS = [
    'input[name*="subject" i]', 'input[id*="subject" i]', 'input[placeholder*="件名"]',
    'input[name*="title" i]', 'input[id*="title" i]',
]
_BODY_SELECTORS = [
    'textarea[name*="body" i]', 'textarea[id*="body" i]', 'textarea[name*="message" i]',
    'textarea[id*="message" i]', 'textarea[placeholder*="内容"]', 'textarea[placeholder*="本文"]',
    'textarea[placeholder*="お問い合わせ"]', 'textarea',
]


def _fill_first_match(page: Page, selectors: list[str], value: str) -> bool:
    for sel in selectors:
        try:
            el = page.query_selector(sel)
            if el and el.is_visible():
                el.fill(value)
                return True
        except Exception:
            pass
    return False


def fill_form(page: Page, subject: str, body: str) -> dict[str, bool]:
    results = {
        "name": _fill_first_match(page, _NAME_SELECTORS, MY_NAME),
        "company": _fill_first_match(page, _COMPANY_SELECTORS, MY_COMPANY),
        "email": _fill_first_match(page, _EMAIL_SELECTORS, MY_EMAIL),
        "subject": _fill_first_match(page, _SUBJECT_SELECTORS, subject),
        "body": _fill_first_match(page, _BODY_SELECTORS, body),
    }
    return results


# ---------------------------------------------------------------------------
# Browser flow
# ---------------------------------------------------------------------------

def open_and_fill_form(company_url: str, contact_url: str, subject: str, body: str) -> str:
    """
    Open browser, navigate to contact page, fill form, and wait for user to submit.
    Returns one of: 'sent', 'cancelled', 'no_form'.
    """
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()

        # Navigate to contact URL or detect it
        resolved_contact_url = contact_url
        if not resolved_contact_url:
            print("  問い合わせページを自動検出中...")
            try:
                page.goto(company_url, timeout=15000, wait_until="domcontentloaded")
                resolved_contact_url = find_contact_url(page, company_url)
            except Exception as e:
                logging.warning(f"HP navigation failed ({company_url}): {e}")

        if not resolved_contact_url:
            print("  問い合わせページが見つかりませんでした。")
            browser.close()
            return "no_form"

        # Navigate to contact page
        try:
            page.goto(resolved_contact_url, timeout=15000, wait_until="domcontentloaded")
        except Exception as e:
            logging.warning(f"Contact page navigation failed ({resolved_contact_url}): {e}")
            browser.close()
            return "no_form"

        # Fill form fields
        fill_results = fill_form(page, subject, body)
        filled = [k for k, v in fill_results.items() if v]
        missing = [k for k, v in fill_results.items() if not v]
        if filled:
            print(f"  入力済み: {', '.join(filled)}")
        if missing:
            print(f"  未入力（フィールドが見つからず）: {', '.join(missing)}")

        if not fill_results["body"]:
            print("  本文フィールドが見つかりませんでした。フォームなしとして記録します。")
            browser.close()
            return "no_form"

        print("\nブラウザで内容を確認して送信ボタンを押してください。")
        answer = input("送信しましたか？ [y/n] > ").strip().lower()

        browser.close()

        if answer == "y":
            return "sent"
        return "cancelled"


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------

def main() -> None:
    df = load_companies()
    pending = df[df["status"] == "未送信"]

    total_pending = len(pending)
    if total_pending == 0:
        print("処理対象の企業がありません（status=未送信 が0件）。")
        return

    processed_today = 0
    today_str = date.today().isoformat()

    indices = pending.index.tolist()
    total = min(len(indices), DAILY_LIMIT)

    for order, idx in enumerate(indices, start=1):
        if processed_today >= DAILY_LIMIT:
            print(f"\n本日の処理上限（{DAILY_LIMIT}社）に達しました。終了します。")
            break

        row = df.loc[idx]
        company_name = row["company_name"]
        industry = row.get("industry", "")
        company_url = row.get("url", "")
        contact_url = row.get("contact_url", "")

        position = f"{order}/{total}"
        print(f"\n--- [{position}] {company_name} を処理中 ---")

        # Step a: HP summary
        summary = ""
        if company_url:
            try:
                print("  HP要約を取得中...")
                summary = researcher.scrape_and_summarize(company_url)
            except Exception as e:
                logging.error(f"[{company_name}] scrape_and_summarize error: {e}")
                print(f"  HP要約取得に失敗しました: {e}")

        # Step b: Generate message
        subject = ""
        body = ""
        try:
            print("  メッセージを生成中...")
            subject, body = generator.generate_message(company_name, industry, summary)
        except Exception as e:
            logging.error(f"[{company_name}] generate_message error: {e}")
            print(f"  メッセージ生成に失敗しました: {e}")
            update_status(df, idx, "スキップ")
            _random_wait()
            continue

        # Step c: Display and prompt
        display_preview(position, company_name, industry, subject, body)
        action = prompt_action()

        if action == "s":
            update_status(df, idx, "スキップ")
            print("  スキップしました。")
            _random_wait()
            continue

        if action == "e":
            subject, body = edit_message(subject, body)
            display_preview(position, company_name, industry, subject, body)
            confirm = input("この内容で送信しますか？ [y/n] > ").strip().lower()
            if confirm != "y":
                update_status(df, idx, "スキップ")
                print("  スキップしました。")
                _random_wait()
                continue

        # Step d: Browser form fill (action == "y" or confirmed after edit)
        try:
            result = open_and_fill_form(company_url, contact_url, subject, body)
        except Exception as e:
            logging.error(f"[{company_name}] browser error: {e}")
            print(f"  ブラウザ処理中にエラーが発生しました: {e}")
            update_status(df, idx, "スキップ")
            _random_wait()
            continue

        if result == "sent":
            update_status(df, idx, "送信済", today_str)
            print("  送信済として記録しました。")
            processed_today += 1
        elif result == "cancelled":
            update_status(df, idx, "キャンセル")
            print("  キャンセルとして記録しました。")
        else:
            update_status(df, idx, "フォームなし")
            print("  フォームなしとして記録しました。")

        _random_wait()

    print(f"\n処理完了。本日送信済: {processed_today} 社")


def _random_wait() -> None:
    wait = random.uniform(3, 8)
    print(f"  {wait:.1f}秒待機中...")
    time.sleep(wait)


if __name__ == "__main__":
    main()
