import asyncio
import html
import json
import os
import smtplib
import ssl
import urllib.parse
import urllib.request
from email.message import EmailMessage
from string import Template

import certifi
import pymysql

# Optional TTS import (pip install edge-tts)
try:
    import edge_tts
    HAS_EDGE_TTS = True
except ImportError:
    HAS_EDGE_TTS = False

# ------------------------------------------------------------------------------
# CONFIGURATION
# ------------------------------------------------------------------------------
DRY_RUN = False       # Set to True to preview HTML & audio locally without sending emails
ENABLE_AUDIO = True   # Set to True to generate and attach an MP3 voice narration
TTS_VOICE = "en-US-AriaNeural"  # Other good options: "en-US-GuyNeural", "en-US-JennyNeural"

DB_CONFIG = {
    "host": os.environ.get("DEVOTION_DB_HOST", "fastsnowboarder.com"),
    "user": os.environ.get("DEVOTION_DB_USER", "fastsnow_devotion"),
    "password": os.environ.get("DEVOTION_DB_PASS", "password123123"),
    "database": os.environ.get("DEVOTION_DB_NAME", "fastsnow_devotion"),
    "charset": "utf8mb4",
    "cursorclass": pymysql.cursors.DictCursor,
}

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 465
SENDER_EMAIL = os.environ.get("DEVOTION_SENDER_EMAIL", "mikehwsnow@gmail.com")
SENDER_NAME = "Daily Grace Devotional"
APP_PASSWORD = os.environ.get("DEVOTION_APP_PASSWORD", "smqpvamodcpmfrkb").replace(" ", "")

PREVIEW_FILE = "devotional_preview.html"
AUDIO_FILE = "todays_devotional.mp3"

# ------------------------------------------------------------------------------
# HTML TEMPLATE (inline CSS with #00008B verse box & #003366 reference)
# ------------------------------------------------------------------------------
HTML_TEMPLATE = Template("""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>$subject</title>
</head>
<body style="margin: 0; padding: 0; background-color: #f4f6f9; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; color: #333333; line-height: 1.6;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background-color: #f4f6f9; padding: 24px 12px;">
    <tr>
      <td align="center">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="max-width: 600px; background-color: #ffffff; border-radius: 8px; overflow: hidden; box-shadow: 0 2px 6px rgba(0,0,0,0.06);">

          <!-- Header -->
          <tr>
            <td style="background-color: #003366; padding: 28px 32px; text-align: left;">
              <h1 style="margin: 0; font-size: 22px; font-weight: 700; color: #ffffff; letter-spacing: 0.3px;">Daily Grace Devotional</h1>
              <p style="margin: 6px 0 0; font-size: 13px; color: #dbe4f0;">$subtitle</p>
            </td>
          </tr>

          <!-- Content Area -->
          <tr>
            <td style="padding: 28px 32px;">

              <!-- Inline Audio Player / Callout -->
              $audio_banner_html

              <!-- Today's Scripture Box -->
              $scripture_box_html

              <!-- Reflection -->
              <h2 style="margin: 0 0 12px; font-size: 18px; font-weight: 700; color: #003366;">$title</h2>
              $body_html

              <!-- Other Helpful Verses -->
              $related_verses_html

              <!-- Prayer -->
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="margin: 24px 0; border-top: 1px solid #e5e9f0; border-bottom: 1px solid #e5e9f0;">
                <tr>
                  <td style="padding: 18px 0;">
                    <h3 style="margin: 0 0 8px; font-size: 15px; font-weight: 700; color: #003366;">A Prayer for Today</h3>
                    <p style="margin: 0; font-size: 15px; font-style: italic; color: #444444;">
                      $prayer
                    </p>
                  </td>
                </tr>
              </table>

              <!-- Put It Into Practice -->
              $practice_html

              <!-- Heart Check-In -->
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="margin-top: 20px; background-color: #f8f9fb; border-radius: 6px; border: 1px solid #e5e9f0;">
                <tr>
                  <td style="padding: 18px 20px; text-align: center;">
                    <h3 style="margin: 0 0 4px; font-size: 15px; font-weight: 700; color: #003366;">How is your heart today?</h3>
                    <p style="margin: 0 0 10px; font-size: 13px; color: #666666;"><em>Need specific prayer? Just <strong>hit reply</strong> to this email&mdash;a real person reads every message.</em></p>
                  </td>
                </tr>
              </table>

            </td>
          </tr>

          <!-- Footer -->
          <tr>
            <td style="background-color: #f0f3f7; padding: 18px 32px; text-align: center; border-top: 1px solid #e5e9f0;">
              <p style="margin: 0; font-size: 11px; color: #666666;">
                You're receiving this because you subscribed to Daily Grace Devotional.
              </p>
            </td>
          </tr>

        </table>
      </td>
    </tr>
  </table>
</body>
</html>
""")


# ------------------------------------------------------------------------------
# HELPERS
# ------------------------------------------------------------------------------
async def _generate_tts_file(text, output_path, voice):
    communicate = edge_tts.Communicate(text, voice)
    await communicate.save(output_path)


def create_audio_narration(script_text, output_path=AUDIO_FILE):
    """Generate an MP3 narration using edge-tts. Returns path on success, else None."""
    if not ENABLE_AUDIO:
        return None
    if not HAS_EDGE_TTS:
        print("[WARN] edge-tts is not installed. Run: pip install edge-tts. Skipping audio.")
        return None
    try:
        asyncio.run(_generate_tts_file(script_text, output_path, TTS_VOICE))
        print(f"[AUDIO] Generated voice narration: {output_path}")
        return output_path
    except Exception as exc:
        print(f"[WARN] Could not generate audio narration: {exc}")
        return None


def cleanup_audio_file(audio_path):
    """Delete the temporary MP3 file if it exists."""
    if audio_path and os.path.exists(audio_path):
        try:
            os.remove(audio_path)
            print(f"[CLEANUP] Deleted temporary audio file: {audio_path}")
        except OSError as exc:
            print(f"[WARN] Could not delete audio file '{audio_path}': {exc}")


def fetch_verse_text(verse_ref):
    """Fetch full verse text from bible-api.com (BSB), falling back to verse_ref."""
    if not verse_ref:
        return ""
    try:
        encoded_ref = urllib.parse.quote(verse_ref.strip())
        url = f"https://bible-api.com/{encoded_ref}?translation=bsb"
        req = urllib.request.Request(url, headers={"User-Agent": "devotionEmail/1.0"})
        ssl_ctx = ssl.create_default_context(cafile=certifi.where())
        with urllib.request.urlopen(req, timeout=10, context=ssl_ctx) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            text = (data.get("text") or "").strip()
            return " ".join(text.split()) if text else verse_ref
    except Exception as exc:
        print(f"[WARN] Could not fetch verse '{verse_ref}': {exc}. Falling back to reference.")
        return verse_ref


def format_paragraphs(text):
    """Convert plain-text line breaks into spaced HTML <p> tags."""
    if not text:
        return ""
    paragraphs = [p.strip() for p in text.strip().split("\n\n") if p.strip()]
    if len(paragraphs) == 1:
        paragraphs = [p.strip() for p in text.strip().splitlines() if p.strip()]
    return "\n".join(
        f'<p style="margin: 0 0 14px; font-size: 15px; color: #333333;">{html.escape(p)}</p>'
        for p in paragraphs
    )


def parse_verse_refs(raw_refs):
    """Split semicolon- or comma-separated verse references cleanly."""
    if not raw_refs:
        return []
    delimiter = ";" if ";" in raw_refs else ","
    return [r.strip() for r in raw_refs.split(delimiter) if r.strip()]


def build_related_verses_section(raw_refs):
    """Return (plain_text_block, html_block) for additional helpful Bible verses."""
    refs = parse_verse_refs(raw_refs)
    if not refs:
        return "", ""

    plain_lines = ["", "Other Helpful Verses (BSB):"]
    html_items = []

    for ref in refs:
        text = fetch_verse_text(ref)
        plain_lines.append(f'- {ref}: "{text}"')
        html_items.append(
            f"""
            <li style="margin-bottom: 10px;">
              <strong style="color: #003366;">{html.escape(ref)}:</strong>
              <span style="font-family: Georgia, 'Times New Roman', serif; font-style: italic; color: #00008B;">
                &ldquo;{html.escape(text)}&rdquo;
              </span>
            </li>
            """
        )

    html_block = f"""
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="margin: 22px 0; background-color: #f8f9fb; border-left: 3px solid #003366; border-radius: 0 4px 4px 0;">
      <tr>
        <td style="padding: 16px 20px;">
          <h3 style="margin: 0 0 10px; font-size: 14px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.5px; color: #003366;">
            Other Helpful Verses
          </h3>
          <ul style="margin: 0; padding-left: 18px; font-size: 14px; line-height: 1.5; color: #333333;">
            {"".join(html_items)}
          </ul>
        </td>
      </tr>
    </table>
    """
    return "\n".join(plain_lines), html_block


def build_scripture_box(verse_text, display_ref):
    """Render Today's Scripture box only when a verse is present."""
    if not verse_text and not display_ref:
        return ""
    return f"""
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="margin-bottom: 24px; background-color: #f0f4fa; border-left: 4px solid #00008B; border-radius: 0 4px 4px 0;">
      <tr>
        <td style="padding: 18px 20px;">
          <div style="font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 1px; color: #003366; margin-bottom: 8px;">Today's Scripture</div>
          <p style="margin: 0 0 10px; font-family: Georgia, 'Times New Roman', serif; font-size: 17px; font-style: italic; color: #00008B; line-height: 1.55;">
            &ldquo;{html.escape(verse_text)}&rdquo;
          </p>
          <p style="margin: 0; font-size: 13px; font-weight: 700; color: #003366;">
            &mdash; {html.escape(display_ref)}
          </p>
        </td>
      </tr>
    </table>
    """


def build_email_content(devotional):
    """Return (subject, plain_text, html_body, audio_script) from a devotional DB row."""
    title = (devotional.get("title") or "Today's Devotion").strip()
    verse_ref = (
        devotional.get("verse_ref")
        or devotional.get("verse")
        or devotional.get("scripture")
        or devotional.get("bible_verse")
        or devotional.get("reference")
        or ""
    ).strip()
    body = (devotional.get("body") or devotional.get("message") or "").strip()
    prayer = (devotional.get("prayer") or "Lord, guide my steps today and fill me with Your peace. Amen.").strip()
    challenge = (devotional.get("challenge") or "").strip()
    related_raw = (devotional.get("related_verses") or "").strip()
    subtitle = "3 min read &bull; Daily Encouragement"

    verse_text = fetch_verse_text(verse_ref) if verse_ref else ""
    display_ref = f"{verse_ref} (BSB)" if verse_ref and "(BSB)" not in verse_ref else verse_ref
    subject = f"{title} — Daily Grace Devotional"

    scripture_box_html = build_scripture_box(verse_text, display_ref)
    related_plain, related_verses_html = build_related_verses_section(related_raw)

    # Clean spoken script for TTS narration
    script_parts = [f"Daily Grace Devotional. {title}."]
    if verse_text and verse_ref:
        script_parts.append(f"Today's scripture is from {verse_ref}. {verse_text}")
    elif verse_text:
        script_parts.append(verse_text)
    if body:
        script_parts.append(body)
    script_parts.append(f"Let us pray. {prayer}")
    if challenge:
        script_parts.append(f"Today's challenge. {challenge}")
    audio_script = " ".join(script_parts)

    # Inline audio player banner shown at the top of the email when audio is enabled
    audio_banner_html = ""
    if ENABLE_AUDIO and HAS_EDGE_TTS:
        audio_banner_html = """
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="margin-bottom: 20px; background-color: #eef5ff; border: 1px solid #cdddf5; border-radius: 6px;">
          <tr>
            <td style="padding: 14px 18px; font-size: 13px; color: #003366;">
              <div style="font-weight: 700; margin-bottom: 8px; font-size: 14px;">
                &#127911; Listen to Today's Devotional
              </div>
              <audio controls style="width: 100%; height: 36px; margin-bottom: 6px;">
                <source src="todays_devotional.mp3" type="audio/mpeg">
                <source src="cid:todays_devotional_audio" type="audio/mpeg">
                Your email app doesn't support inline audio.
              </audio>
              <div style="font-size: 12px; color: #4a607a;">
                If the player doesn't appear in Gmail or Outlook, tap the attached <strong>todays_devotional.mp3</strong> file below to listen.
              </div>
            </td>
          </tr>
        </table>
        """

    # Plain-text fallback
    plain_parts = [
        f"{title}",
        "=" * len(title),
        "",
    ]
    if verse_text:
        plain_parts.append(f'"{verse_text}"')
    if display_ref:
        plain_parts.append(f"— {display_ref}")
    if verse_text or display_ref:
        plain_parts.append("")
    plain_parts.append(body)
    if related_plain:
        plain_parts.append(related_plain)
    plain_parts.extend([
        "",
        "A Prayer for Today:",
        prayer,
    ])
    if challenge:
        plain_parts.extend(["", f"Today's Challenge: {challenge}"])
    plain_text = "\n".join(plain_parts).strip()

    # Optional "Put It Into Practice" section
    practice_html = ""
    if challenge:
        practice_html = f"""
        <h3 style="margin: 0 0 10px; font-size: 15px; font-weight: 700; color: #003366;">Put It Into Practice</h3>
        <ul style="margin: 0 0 16px; padding-left: 20px; font-size: 14px; color: #333333;">
          <li style="margin-bottom: 6px;"><strong>Today's Challenge:</strong> {html.escape(challenge)}</li>
        </ul>
        """

    html_body = HTML_TEMPLATE.substitute(
        subject=html.escape(subject),
        subtitle=subtitle,
        audio_banner_html=audio_banner_html,
        scripture_box_html=scripture_box_html,
        title=html.escape(title),
        body_html=format_paragraphs(body),
        related_verses_html=related_verses_html,
        prayer=html.escape(prayer),
        practice_html=practice_html,
    )

    return subject, plain_text, html_body, audio_script


# ------------------------------------------------------------------------------
# DATABASE & EMAIL PIPELINE
# ------------------------------------------------------------------------------
def get_next_devotional(conn):
    with conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT * FROM devotionals
            WHERE used_count = (SELECT MIN(used_count) FROM devotionals)
            ORDER BY RAND()
            LIMIT 1
            """
        )
        return cursor.fetchone()


def get_active_recipients(conn):
    with conn.cursor() as cursor:
        cursor.execute("SELECT email FROM recipients WHERE is_active = 1")
        return [row["email"].strip() for row in cursor.fetchall() if row.get("email")]


def mark_devotional_used(conn, devotional_id):
    with conn.cursor() as cursor:
        cursor.execute(
            """
            UPDATE devotionals
            SET used_count = used_count + 1, last_sent_at = NOW()
            WHERE id = %s
            """,
            (devotional_id,),
        )
    conn.commit()


def send_email(subject, plain_text, html_body, recipients, audio_path=None):
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"{SENDER_NAME} <{SENDER_EMAIL}>"
    msg["To"] = SENDER_EMAIL
    msg["Bcc"] = ", ".join(recipients)

    msg.set_content(plain_text)
    msg.add_alternative(html_body, subtype="html")

    if audio_path and os.path.exists(audio_path):
        with open(audio_path, "rb") as f:
            msg.add_attachment(
                f.read(),
                maintype="audio",
                subtype="mpeg",
                filename=os.path.basename(audio_path),
                cid="todays_devotional_audio",
            )

    context = ssl.create_default_context(cafile=certifi.where())
    with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=context) as server:
        server.login(SENDER_EMAIL, APP_PASSWORD)
        server.send_message(msg)


def main():
    conn = pymysql.connect(**DB_CONFIG)
    audio_path = None
    try:
        devotional = get_next_devotional(conn)
        if not devotional:
            print("[ERROR] No devotionals found in database.")
            return

        recipients = get_active_recipients(conn)
        if not recipients:
            print("[ERROR] No active recipients found in database.")
            return

        subject, plain_text, html_body, audio_script = build_email_content(devotional)
        audio_path = create_audio_narration(audio_script)

        if DRY_RUN:
            with open(PREVIEW_FILE, "w", encoding="utf-8") as f:
                f.write(html_body)
            print(f"[DRY RUN] Subject: {subject}")
            print(f"[DRY RUN] Recipients count: {len(recipients)}")
            print(f"[DRY RUN] Audio file: {audio_path or 'None'} (kept for local preview)")
            print(f"[DRY RUN] Preview saved to {PREVIEW_FILE}. Database not updated.")
            return

        send_email(subject, plain_text, html_body, recipients, audio_path=audio_path)
        mark_devotional_used(conn, devotional["id"])
        print(f"[SENT] Devotional ID {devotional['id']} sent to {len(recipients)} recipient(s).")
    finally:
        if not DRY_RUN:
            cleanup_audio_file(audio_path)
        conn.close()


if __name__ == "__main__":
    main()