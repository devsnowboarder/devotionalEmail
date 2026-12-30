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

# Supported translations on bible-api.com include: "web" (default), "kjv", "asv", "bbe"
BIBLE_TRANSLATION = os.getenv("BIBLE_TRANSLATION", "web")


def fetch_bible_verse(verse_ref: str, translation: str = BIBLE_TRANSLATION) -> str | None:
    """Fetches the full verse text from bible-api.com for a given reference."""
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
                return f'"{text}"\n— {reference} ({trans_name})'
    except (urllib.error.URLError, json.JSONDecodeError, TimeoutError) as e:
        print(f"Warning: Could not fetch verse text for '{verse_ref}': {e}")

    return None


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


def send_devotional_email(subject: str, body: str, bcc_list: list[str]) -> None:
    """Sends the email via Gmail SMTP_SSL (port 465) using Bcc to hide recipients."""
    msg = EmailMessage()
    msg["From"] = SENDER_EMAIL
    msg["To"] = SENDER_EMAIL  # Keeps recipient addresses hidden from each other
    msg["Bcc"] = ", ".join(bcc_list)
    msg["Subject"] = subject
    msg.set_content(body)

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
        verse_block = ""
        if verse_ref:
            fetched_verse = fetch_bible_verse(verse_ref)
            verse_block = f"{fetched_verse}\n\n" if fetched_verse else f"{verse_ref}\n\n"

        subject = f"Daily Devotional: {devotional['title']}"
        body = f"{devotional['title']}\n\n{verse_block}{devotional['message']}\n"

        send_devotional_email(subject, body, recipients)
        mark_devotional_sent(conn, devotional["id"])

        print(
            f"Sent devotional #{devotional['id']} ('{devotional['title']}') "
            f"to {len(recipients)} recipient(s) via Bcc."
        )
    finally:
        conn.close()


if __name__ == "__main__":
    main()