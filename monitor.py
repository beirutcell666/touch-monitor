"""Watch touch.com.lb/en/book-number (Regular + Categorized tiers) and send new numbers to Telegram."""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = "https://touch.com.lb/en/book-number"
PREFIXES = os.environ.get("PREFIXES", "03,70,71,76,78,79,81").split(",")
NUMBER_TYPES = os.environ.get("NUMBER_TYPES", "Regular,Categorized").split(",")
TIERS = os.environ.get("TIERS", "Chrome,Bronze,Silver,Gold,Diamond B,Diamond A").split(",")
STATE = Path("seen.json")
TOKEN = "".join(os.environ["TELEGRAM_B
