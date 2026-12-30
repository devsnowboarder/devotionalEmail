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

# ------------------------------------------------------------------------------
# CONFIGURATION
# ------------------------------------------------------------------------------
DRY_RUN = False  # Set to False to actually send emails and update used_count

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
SENDER_EMAIL = os.environ.get("DEVOTION_SENDER_EMAIL", "").strip()
SENDER_NAME = "Daily Grace Devotional"
APP_PASSWORD = os.environ.get("DEVOTION_APP_PASSWORD", "").replace(" ", "").strip()

PREVIEW_FILE = "devotional_preview.html"
