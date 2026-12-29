import os
import smtplib
import ssl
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

        subject = f"Daily Devotional: {devotional['title']}"
        body = f"{devotional['title']}\n\n{devotional['message']}\n"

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