import html
import json
import os
import smtplib
import ssl
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage
import pymysql
from pymysql.cursors import DictCursor

# --- Gmail Configuration ---
SENDER_EMAIL = os.getenv("GMAIL_USER", "mikehwsnow@gmail.com")
# 16-character Gmail App Password with no spaces
APP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD", "yislfiebornyquxj").replace(" ", "")

# --- Dry Run Configuration ---
# Set DRY_RUN=1 (or true/yes) in your environment to preview without sending
DRY_RUN = os.getenv("DRY_RUN", "false").strip().lower() in ("1", "true", "yes")
PREVIEW_HTML_PATH = "devotional_preview.html"

# --- MySQL Configuration ---
# Use "fastsnowboarder.com" when running locally on your Mac.
# Use "localhost" if running directly on the server via SSH or cron.
DB_CONFIG = {
    "host": os.getenv("MYSQL_HOST", "fastsnowboarder.com"),
    "user": os.getenv("MYSQL_USER", "fastsnow_devotion"),
    "password": os.getenv("MYSQL_PASSWORD", "password123123"),
    "database": os.getenv("MYSQL_DB", "fastsnow_devotion"),
    "charset": "utf8mb4",
    "cursorclass": DictCursor,
}

# Supported translations on bible-api.com include: "web", "bsb", "kjv", "asv", "bbe"
BIBLE_TRANSLATION = os.getenv("BIBLE_TRANSLATION", "bsb")


def fetch_bible_verse(verse_ref: str, translation: str = BIBLE_TRANSLATION) -> dict | None:
    """Fetches verse text and metadata from bible-api.com for a given reference."""
    encoded_ref = urllib.parse.quote(verse_ref.strip())
    url = f"https://bible-api.com/{encoded_ref}?translation={translation}"
    req = urllib.request.Request(url, headers={"User-Agent": "DailyDevotionalScript/1.0"})

    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            data = json.loads(response.read().decode("utf-8"))
            text = (data.get("text") or "").strip()
            reference = (data.get("reference") or verse_ref).strip()
            trans_name = (data.get("translation_id") or translation).upper()
            if text:
                return {
                    "text": text,
                    "reference": reference,
                    "translation": trans_name,
                }
    except (urllib.error.URLError, json.JSONDecodeError, TimeoutError) as e:
        print(f"Warning: Could not fetch verse text for '{verse_ref}': {e}")

    return None


def build_email_bodies(devotional: dict, verse_data: dict | None) -> tuple[str, str]:
    """Returns (text_body, html_body) for a devotional record."""
    title = devotional["title"].strip()
    message = devotional["message"].strip()
    verse_ref = (devotional.get("verse_ref") or "").strip()

    # Plain-text version
    if verse_data:
        verse_text = (
            f'"{verse_data["text"]}"\n'
            f'— {verse_data["reference"]} ({verse_data["translation"]})\n\n'
        )
    elif verse_ref:
        verse_text = f"{verse_ref}\n\n"
    else:
        verse_text = ""

    text_body = f"{title}\n\n{verse_text}{message}\n"

    # Safely escape content for HTML and preserve line breaks
    safe_title = html.escape(title)
    safe_message = html.escape(message).replace("\n", "<br>\n")

    verse_html = ""
    if verse_data:
        safe_v_text = html.escape(verse_data["text"]).replace("\n", "<br>\n")
        safe_v_ref = html.escape(f'{verse_data["reference"]} ({verse_data["translation"]})')
        verse_html = (
            '<div style="margin: 20px 0; padding: 16px 20px; '
            'border-left: 4px solid #00008B; background-color: #F4F7FA; '
            'border-radius: 0 6px 6px 0;">'
            f'<p style="margin: 0 0 8px 0; color: #00008B; font-style: italic; font-size: 16px; line-height: 1.6;">'
            f'&ldquo;{safe_v_text}&rdquo;</p>'
            f'<p style="margin: 0; color: #003366; font-size: 14px; font-weight: bold;">'
            f'&mdash; {safe_v_ref}</p>'
            '</div>'
        )
    elif verse_ref:
        safe_ref = html.escape(verse_ref)
        verse_html = (
            '<div style="margin: 20px 0; padding: 12px 16px; '
            'border-left: 4px solid #00008B; background-color: #F4F7FA; '
            'color: #00008B; font-weight: bold; font-size: 15px;">'
            f'{safe_ref}</div>'
        )

    html_body = f"""\
<!DOCTYPE html>
<html lang="en">
  <head>
    <meta charset="UTF-8">
    <title>{safe_title}</title>
  </head>
  <body style="margin: 0; padding: 24px; background-color: #F9FAFB; font-family: Georgia, serif; color: #333333;">
    <div style="max-width: 600px; margin: 0 auto; background-color: #FFFFFF; padding: 32px; border-radius: 8px; border: 1px solid #E5E7EB;">
      <p style="margin: 0 0 6px 0; font-family: Arial, sans-serif; font-size: 12px; text-transform: uppercase; letter-spacing: 1px; color: #6B7280;">
        Daily Devotional
      </p>
      <h2 style="margin: 0 0 16px 0; color: #1A252F; font-size: 24px; border-bottom: 1px solid #E5E7EB; padding-bottom: 12px;">
        {safe_title}
      </h2>
      {verse_html}
      <p style="font-size: 16px; line-height: 1.7; margin: 20px 0 0 0; color: #374151;">
        {safe_message}
      </p>
    </div>
  </body>
</html>
"""
    return text_body, html_body


def load_recipients_from_db(conn) -> list[str]:
    """Fetches all active recipient emails from the 'recipients' table."""
    with conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT email
            FROM recipients
            WHERE is_active = 1
            ORDER BY id ASC
            """
        )
        rows = cursor.fetchall()
        return [row["email"].strip() for row in rows if row["email"]]


def get_next_devotional(conn) -> dict | None:
    """Fetches a random devotional with the lowest used_count (unsent first)."""
    with conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, title, message, verse_ref
            FROM devotionals
            ORDER BY used_count ASC, RAND()
            LIMIT 1
            """
        )
        return cursor.fetchone()


def mark_devotional_sent(conn, devotional_id: int) -> None:
    """Increments used_count and updates last_sent_at for the sent devotional."""
    with conn.cursor() as cursor:
        cursor.execute(
            """
            UPDATE devotionals
            SET used_count = used_count + 1,
                last_sent_at = NOW()
            WHERE id = %s
            """,
            (devotional_id,),
        )
    conn.commit()


def send_devotional_email(
    subject: str, text_body: str, html_body: str, bcc_list: list[str]
) -> None:
    """Sends a multipart email (plain-text + HTML) via Gmail SMTP_SSL using Bcc."""
    msg = EmailMessage()
    msg["From"] = SENDER_EMAIL
    msg["To"] = SENDER_EMAIL  # Keeps recipient addresses hidden from each other
    msg["Bcc"] = ", ".join(bcc_list)
    msg["Subject"] = subject

    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    context = ssl.create_default_context()
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=context) as server:
        # Uncomment below if you need to troubleshoot SMTP authentication
        # server.set_debuglevel(1)
        server.login(SENDER_EMAIL, APP_PASSWORD)
        server.send_message(msg)


def main():
    conn = pymysql.connect(**DB_CONFIG)
    try:
        recipients = load_recipients_from_db(conn)
        if not recipients:
            print("No active recipients found in the 'recipients' table. Aborting.")
            return

        devotional = get_next_devotional(conn)
        if not devotional:
            print("No devotionals found in the 'devotionals' table.")
            return

        verse_ref = (devotional.get("verse_ref") or "").strip()
        verse_data = fetch_bible_verse(verse_ref) if verse_ref else None

        subject = f"Daily Devotional: {devotional['title']}"
        text_body, html_body = build_email_bodies(devotional, verse_data)

        if DRY_RUN:
            with open(PREVIEW_HTML_PATH, "w", encoding="utf-8") as f:
                f.write(html_body)

            print("=" * 60)
            print("DRY RUN MODE — No email sent and used_count was NOT updated.")
            print(f"Devotional ID : #{devotional['id']}")
            print(f"Recipients    : {len(recipients)} active (Bcc)")
            print(f"Subject       : {subject}")
            print(f"HTML Preview  : Saved to {PREVIEW_HTML_PATH}")
            print("-" * 60)
            print(text_body)
            print("=" * 60)
            return

        send_devotional_email(subject, text_body, html_body, recipients)
        mark_devotional_sent(conn, devotional["id"])

        print(
            f"Sent devotional #{devotional['id']} ('{devotional['title']}') "
            f"to {len(recipients)} recipient(s) via Bcc."
        )
    finally:
        conn.close()


if __name__ == "__main__":
    main()