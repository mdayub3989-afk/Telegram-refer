# =============================================================================
#  ⚡ AYUB REFER ENGINE (v1.3)
#  Automated Multi-Account Telegram Referral Controller
#  Built & Maintained by: Md Ayub (@just_ayub_md)
#  Note: Edit the BRANDING constants below anytime without touching logic.
# =============================================================================

import asyncio
import io
import json
import logging
import os
import random
import re
import signal
import socket
import time
import unicodedata
import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse, parse_qs

import aiohttp
import httpx
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.constants import ParseMode
from telegram.error import BadRequest, NetworkError, TelegramError, TimedOut
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)
from telegram.request import HTTPXRequest
from telethon import TelegramClient
from telethon.errors import (
    AuthKeyUnregisteredError,
    BotResponseTimeoutError,
    ChannelsTooMuchError,
    FloodWaitError,
    InviteHashExpiredError,
    InviteHashInvalidError,
    InviteRequestSentError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    SessionPasswordNeededError,
    UserAlreadyParticipantError,
    UserDeactivatedBanError,
    UserDeactivatedError,
)
from telethon.sessions import StringSession
from telethon.tl.functions.channels import JoinChannelRequest, LeaveChannelRequest
from telethon.tl.functions.messages import (
    DeleteChatUserRequest,
    ImportChatInviteRequest,
    StartBotRequest,
)
from telethon.tl.types import (
    Channel,
    Chat,
    InputPeerChannel,
    InputPeerChat,
    InputUserSelf,
    MessageEntityMention,
    MessageEntityTextUrl,
    MessageEntityUrl,
)

try:
    from telethon.tl.functions.chatlists import (
        CheckChatlistInviteRequest,
        JoinChatlistInviteRequest,
    )
    from telethon.tl.types.chatlists import ChatlistInvite, ChatlistInviteAlready
except ImportError:
    CheckChatlistInviteRequest = None
    JoinChatlistInviteRequest = None
    ChatlistInvite = None
    ChatlistInviteAlready = None

# =============================================================================
# LOGGING & CONFIGURATION
# =============================================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
# =============================================================================
# BRANDING CONFIGURATION (Edit here to customize everywhere)
# =============================================================================

BRAND_NAME = "Ayub Refer Engine"
BRAND_VERSION = "v1.3"
DEVELOPER_NAME = "Md Ayub"
DEVELOPER_HANDLE = "@just_ayub_md"
DEVELOPER_URL = "https://instagram.com/just_ayub_md"
BRAND_CREDIT_HTML = (
    f'⚡ <i>Powered by <b>{BRAND_NAME}</b> • '
    f'Dev: <a href="{DEVELOPER_URL}">{DEVELOPER_NAME} ({DEVELOPER_HANDLE})</a></i>'
)

logger = logging.getLogger("AyubReferEngine")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("telethon").setLevel(logging.WARNING)

# Force IPv4 preference to avoid flaky IPv6 ConnectError on GitHub Actions runners
_ORIG_GETADDRINFO = socket.getaddrinfo


def _ipv4_preferred_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    if family == 0:
        try:
            ipv4_res = _ORIG_GETADDRINFO(host, port, socket.AF_INET, type, proto, flags)
            if ipv4_res:
                return ipv4_res
        except socket.gaierror:
            pass
    return _ORIG_GETADDRINFO(host, port, family, type, proto, flags)


socket.getaddrinfo = _ipv4_preferred_getaddrinfo


class RetryingHTTPXRequest(HTTPXRequest):
    """Automatically retries transient TCP ConnectError / RemoteProtocolError."""

    async def do_request(self, *args, **kwargs):
        last_exc = None
        for attempt in range(3):
            try:
                return await super().do_request(*args, **kwargs)
            except (NetworkError, TimedOut, httpx.ConnectError, httpx.ConnectTimeout, httpx.RemoteProtocolError) as exc:
                last_exc = exc
                cause = getattr(exc, "__cause__", None)
                is_connect_err = isinstance(
                    exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.RemoteProtocolError)
                ) or isinstance(
                    cause, (httpx.ConnectError, httpx.ConnectTimeout, httpx.RemoteProtocolError)
                ) or any(
                    k in str(exc)
                    for k in ("ConnectError", "ConnectTimeout", "RemoteProtocolError", "Server disconnected")
                )
                if not is_connect_err or attempt == 2:
                    raise
                delay = 1.5 * (attempt + 1)
                logger.warning("Transient network error (attempt %d/3), retrying in %.1fs: %s", attempt + 1, delay, exc)
                await asyncio.sleep(delay)
        raise last_exc

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
API_ID = int(os.getenv("API_ID", "0").strip() or "0")
API_HASH = os.getenv("API_HASH", "").strip()
ADMIN_IDS = {
    int(x.strip())
    for x in os.getenv("ADMIN_ID", "").split(",")
    if x.strip().lstrip("-").isdigit()
}
STORAGE_CHANNEL_ID = int(os.getenv("STORAGE_CHANNEL_ID", "0").strip() or "0")

# GitHub Actions 24/7 Auto-Handoff Config
GH_PAT = os.getenv("GH_PAT", "").strip()
GITHUB_REPOSITORY = os.getenv("GITHUB_REPOSITORY", "").strip()
WORKFLOW_FILE = os.getenv("WORKFLOW_FILE", "run_bot.yml").strip()
GITHUB_BRANCH = os.getenv("GITHUB_REF_NAME", "main").strip() or "main"
RUN_DURATION_MINUTES = int(os.getenv("RUN_DURATION_MINUTES", "340").strip() or "340")

IST = timezone(timedelta(hours=5, minutes=30))
START_TIME = time.time()

# Verify-button keywords for Smart Auto-Detect mode
AUTO_VERIFY_KEYWORDS = [
    "joined",
    "i joined",
    "check",
    "verify",
    "verified",
    "confirm",
    "done",
    "claim",
    "continue",
    "next",
    "✅",
    "✔",
]

# Terms & Conditions / Consent button patterns (word-boundary matched to avoid 'disagree')
AUTO_AGREE_PATTERNS = [
    r"\bi\s+agree\b",
    r"\bi\s+accept\b",
    r"\bagree\b",
    r"\baccept\b",
    r"\bconsent\b",
    r"\bi\s+understand\b",
    r"\bunderstood\b",
    r"\bproceed\b",
    r"\baccept\s+terms\b",
    r"\bagree\s*&\s*continue\b",
    r"\baccept\s*&\s*continue\b",
]

# Never click buttons containing these negative/reject keywords during auto-agree
NEGATIVE_BUTTON_WORDS = [
    "disagree",
    "decline",
    "reject",
    "refuse",
    "deny",
    "don't",
    "dont",
    "do not",
    "not agree",
    "cancel",
    "exit",
    "leave",
    "quit",
    "❌",
    "✖",
    "🚫",
]

# Strict keywords for Image Captcha Admin Relay (prevents false popups on welcome banners)
CAPTCHA_KEYWORDS = [
    "captcha",
    "human",
    "not a robot",
    "prove you",
    "enter the code",
    "type the code",
    "code shown",
    "security check",
    "security code",
    "verification code",
    "enter the characters",
    "type the characters",
    "letters shown",
]

# Keywords that indicate a message is asking the user to reply with a math answer
MATH_PROMPT_KEYWORDS = [
    "solve",
    "captcha",
    "verify",
    "verification",
    "answer",
    "type",
    "enter",
    "reply",
    "calculate",
    "human",
    "robot",
    "math",
    "number",
    "result",
    "sum",
    "security",
]

# =============================================================================
# IN-MEMORY STATE & DATABASE STRUCTURE
# =============================================================================

def default_db() -> Dict[str, Any]:
    return {
        "accounts": [],          # List of {phone, session, user_id, name, username, added_at, status}
        "formats": {},           # bot_username_lower -> recipe dict
        "joined_channels": {},   # phone -> list of {id, access_hash, title, username, type, joined_at}
        "refer_history": {},     # bot_username_lower -> list of phones
        "banned_users": [],      # list of int user_ids
        "pending_requests": {},  # req_id -> request dict
        "settings": {
            "delay_min": 15,
            "delay_max": 30,
            "user_cooldown": 120,
            "skip_duplicates": True,
            "captcha_relay": True,
        },
        "meta": {
            "last_db_msg_id": None,
            "total_refers_done": 0,
        },
    }


DB: Dict[str, Any] = default_db()
DB_LOCK = asyncio.Lock()

# Runtime state (not persisted)
TASK_QUEUE: asyncio.Queue = asyncio.Queue()
ACTIVE_TASK: Optional[Dict[str, Any]] = None
ACTIVE_CANCEL_EVENT: Optional[asyncio.Event] = None
ACTIVE_CAPTCHA_RELAY: Optional[Dict[str, Any]] = None
QUEUED_TASKS: List[Dict[str, Any]] = []

USER_LAST_SUBMIT: Dict[int, float] = {}
ADMIN_STATES: Dict[int, Dict[str, Any]] = {}  # admin_id -> interactive wizard state
PENDING_ADMIN_RUNS: Dict[str, Dict[str, Any]] = {}  # temp_id -> link payload

HANDOFF_IN_PROGRESS = False
SHUTDOWN_EVENT = asyncio.Event()


# =============================================================================
# HELPERS
# =============================================================================

def now_ist() -> str:
    return datetime.now(IST).strftime("%d-%b-%Y %I:%M:%S %p IST")


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


def escape_html(text: Any) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def format_duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}h {m}m {s}s"
    if m > 0:
        return f"{m}m {s}s"
    return f"{s}s"


def parse_referral_link(text: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """
    Returns (bot_username, ref_code, error_reason).
    Only supports standard Telegram bot ?start= links (MiniApp ?startapp= rejected).
    """
    if not text:
        return None, None, "Empty link."

    # Find first t.me or telegram.me URL in text
    match = re.search(
        r"(https?://)?(www\.)?(t\.me|telegram\.me)/([A-Za-z0-9_]+)(\?[^\s]+)?",
        text.strip(),
        re.IGNORECASE,
    )
    if not match:
        return None, None, "Valid Telegram bot link nahi mila. Format: https://t.me/BotName?start=code"

    bot_username = match.group(4).strip()
    query_part = match.group(5) or ""

    if bot_username.lower() in {"joinchat", "addstickers", "share", "proxy", "socks", "iv", "s", "c"}:
        return None, None, "Ye bot referral link nahi hai."

    full_url = f"https://t.me/{bot_username}{query_part}"
    parsed = urlparse(full_url)
    qs = parse_qs(parsed.query)

    if "startapp" in qs:
        return None, None, "MiniApp (?startapp=) links supported nahi hain. Sirf standard (?start=) bot links bhejo."

    ref_code = qs.get("start", [""])[0].strip()
    if not ref_code:
        return None, None, "Link me '?start=code' missing hai. Poora referral link bhejo."

    return bot_username, ref_code, None


def admin_reply_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton("🚀 New Refer"), KeyboardButton("👥 Accounts")],
            [KeyboardButton("🧹 Leave Channels"), KeyboardButton("⚙️ Bot Formats")],
            [KeyboardButton("📊 Queue & Status"), KeyboardButton("🔧 Settings")],
        ],
        resize_keyboard=True,
    )


def get_account_by_phone(phone: str) -> Optional[Dict[str, Any]]:
    for acc in DB["accounts"]:
        if acc["phone"] == phone:
            return acc
    return None


def total_tracked_channels() -> int:
    return sum(len(v) for v in DB["joined_channels"].values())


# =============================================================================
# STORAGE CHANNEL DATABASE SYNC
# =============================================================================

def merge_defaults(loaded: Dict[str, Any]) -> Dict[str, Any]:
    base = default_db()
    for k, v in base.items():
        if k not in loaded:
            loaded[k] = v
        elif isinstance(v, dict) and isinstance(loaded[k], dict):
            for sk, sv in v.items():
                loaded[k].setdefault(sk, sv)
    return loaded


async def load_db(bot) -> None:
    global DB
    if not STORAGE_CHANNEL_ID:
        logger.warning("STORAGE_CHANNEL_ID set nahi hai! Data memory me hi rahega.")
        return

    try:
        chat = await bot.get_chat(STORAGE_CHANNEL_ID)
        pinned = chat.pinned_message
        if pinned and pinned.document:
            tg_file = await bot.get_file(pinned.document.file_id)
            raw = await tg_file.download_as_bytearray()
            loaded = json.loads(raw.decode("utf-8"))
            DB = merge_defaults(loaded)
            DB["meta"]["last_db_msg_id"] = pinned.message_id
            logger.info(
                "DB loaded from storage channel: %d accounts, %d formats",
                len(DB["accounts"]),
                len(DB["formats"]),
            )
        else:
            logger.info("Storage channel me koi pinned DB nahi mili. Fresh DB create ho raha hai...")
            await save_db(bot)
    except Exception as e:
        logger.error("DB load failed: %s", e)
        for aid in ADMIN_IDS:
            try:
                await bot.send_message(
                    aid,
                    f"⚠️ Storage Channel ({STORAGE_CHANNEL_ID}) access error: {e}\n"
                    f"Check karo ki bot us private channel me Admin hai (Post + Pin + Delete permission ke saath).",
                )
            except Exception:
                pass


async def save_db(bot) -> bool:
    if not STORAGE_CHANNEL_ID:
        return False

    async with DB_LOCK:
        old_msg_id = DB.get("meta", {}).get("last_db_msg_id")
        try:
            payload = json.dumps(DB, indent=2, ensure_ascii=False).encode("utf-8")
            bio = io.BytesIO(payload)
            bio.name = "ayub_refer_db.json"

            caption = (
                f"#AYUB_REFER_DB | {BRAND_NAME} {BRAND_VERSION}\n"
                f"Accounts: {len(DB['accounts'])} | Formats: {len(DB['formats'])} | "
                f"Tracked Joins: {total_tracked_channels()}\n"
                f"Updated: {now_ist()}\n"
                f"Built by {DEVELOPER_NAME} ({DEVELOPER_HANDLE})"
            )
            msg = await bot.send_document(
                chat_id=STORAGE_CHANNEL_ID,
                document=bio,
                caption=caption,
                disable_notification=True,
            )
            await bot.pin_chat_message(
                chat_id=STORAGE_CHANNEL_ID,
                message_id=msg.message_id,
                disable_notification=True,
            )
            DB["meta"]["last_db_msg_id"] = msg.message_id

            # Delete previous DB message to keep channel tidy
            if old_msg_id and old_msg_id != msg.message_id:
                try:
                    await bot.delete_message(chat_id=STORAGE_CHANNEL_ID, message_id=old_msg_id)
                except Exception:
                    pass
            return True
        except Exception as e:
            logger.error("DB save failed: %s", e)
            return False


# =============================================================================
# TELETHON USERBOT ENGINE (REFER, AUTO-DETECT, FORMAT RECIPES, LEAVE CHANNELS)
# =============================================================================

def extract_channels_from_messages(messages: list, target_bot_username: str) -> List[str]:
    """Scan messages (buttons + text + entities) for Telegram channel/group links."""
    found: List[str] = []
    seen = set()
    bot_lower = target_bot_username.lower().lstrip("@")

    def add_link(raw_link: str):
        if not raw_link:
            return
        raw_link = raw_link.strip().rstrip(".,);!\"'")

        # Telegram Folder / Chatlist invite link (t.me/addlist/<slug>)
        folder = re.search(r"(?:https?://)?(?:t\.me|telegram\.me)/addlist/([A-Za-z0-9_-]+)", raw_link, re.IGNORECASE)
        if folder:
            canonical = f"https://t.me/addlist/{folder.group(1)}"
            if canonical.lower() not in seen:
                seen.add(canonical.lower())
                found.append(canonical)
            return

        # Private invite link
        priv = re.search(r"(?:https?://)?(?:t\.me|telegram\.me)/(?:\+|joinchat/)([A-Za-z0-9_-]+)", raw_link, re.IGNORECASE)
        if priv:
            canonical = f"https://t.me/+{priv.group(1)}"
            if canonical.lower() not in seen:
                seen.add(canonical.lower())
                found.append(canonical)
            return

        # Public t.me link
        pub = re.search(r"(?:https?://)?(?:t\.me|telegram\.me)/([A-Za-z0-9_]{4,32})(?:[/?#]|$)", raw_link, re.IGNORECASE)
        if pub:
            uname = pub.group(1)
            ul = uname.lower()
            if ul in {bot_lower, "joinchat", "addlist", "share", "addstickers", "proxy", "socks", "iv", "s", "c"}:
                return
            if ul.endswith("bot"):
                return
            canonical = f"@{uname}"
            if canonical.lower() not in seen:
                seen.add(canonical.lower())
                found.append(canonical)
            return

        # @username
        if raw_link.startswith("@"):
            uname = raw_link.lstrip("@")
            ul = uname.lower()
            if len(uname) >= 4 and ul != bot_lower and not ul.endswith("bot"):
                canonical = f"@{uname}"
                if canonical.lower() not in seen:
                    seen.add(canonical.lower())
                    found.append(canonical)

    for msg in messages:
        if not msg:
            continue
        # 1. URL buttons
        if msg.buttons:
            for row in msg.buttons:
                for btn in row:
                    url = getattr(btn, "url", None)
                    if url and ("t.me/" in url.lower() or "telegram.me/" in url.lower()):
                        add_link(url)

        # 2. Entities
        text = msg.message or ""
        if msg.entities:
            for ent in msg.entities:
                if isinstance(ent, MessageEntityTextUrl) and ent.url:
                    add_link(ent.url)
                elif isinstance(ent, (MessageEntityUrl, MessageEntityMention)):
                    snippet = text[ent.offset : ent.offset + ent.length]
                    add_link(snippet)

        # 3. Regex fallback on message text
        for m in re.finditer(r"(?:https?://)?(?:t\.me|telegram\.me)/(?:addlist/|\+|joinchat/)?[A-Za-z0-9_-]+", text, re.IGNORECASE):
            add_link(m.group(0))
        for m in re.finditer(r"@[A-Za-z0-9_]{4,32}", text):
            add_link(m.group(0))

    return found


def record_joined_channel(phone: str, chat_obj: Any) -> None:
    """Save only newly joined channels/groups so personal channels are never touched."""
    if not chat_obj:
        return
    chat_id = getattr(chat_obj, "id", None)
    if not chat_id:
        return

    entry = {
        "id": int(chat_id),
        "access_hash": getattr(chat_obj, "access_hash", None),
        "title": getattr(chat_obj, "title", "") or getattr(chat_obj, "username", "") or str(chat_id),
        "username": getattr(chat_obj, "username", None),
        "type": "channel" if isinstance(chat_obj, Channel) else "chat",
        "joined_at": now_ist(),
    }
    ch_list = DB["joined_channels"].setdefault(phone, [])
    if not any(c["id"] == entry["id"] for c in ch_list):
        ch_list.append(entry)


async def join_folder_link(client: TelegramClient, phone: str, slug: str) -> Tuple[str, int]:
    """Join all missing channels/groups inside a Telegram Folder invite (t.me/addlist/<slug>)."""
    if CheckChatlistInviteRequest is None or JoinChatlistInviteRequest is None:
        return "unsupported_folder", 0

    try:
        invite = await client(CheckChatlistInviteRequest(slug=slug))
        chats = getattr(invite, "chats", []) or []
        chats_by_id: Dict[int, Any] = {}
        for c in chats:
            cid = getattr(c, "id", None)
            if cid is not None:
                chats_by_id[int(cid)] = c

        if ChatlistInviteAlready is not None and isinstance(invite, ChatlistInviteAlready):
            target_peers = list(getattr(invite, "missing_peers", []) or [])
            if not target_peers:
                return "already", 0
        else:
            target_peers = list(getattr(invite, "peers", []) or [])

        input_peers = []
        joined_objs = []
        for p in target_peers:
            pid = getattr(p, "channel_id", None) or getattr(p, "chat_id", None) or getattr(p, "user_id", None)
            cobj = chats_by_id.get(int(pid)) if pid is not None else None
            if cobj is not None:
                if isinstance(cobj, Channel) and getattr(cobj, "access_hash", None) is not None:
                    input_peers.append(InputPeerChannel(int(cobj.id), int(cobj.access_hash)))
                    joined_objs.append(cobj)
                    continue
                if isinstance(cobj, Chat):
                    input_peers.append(InputPeerChat(int(cobj.id)))
                    joined_objs.append(cobj)
                    continue
            try:
                ip = await client.get_input_entity(p)
                input_peers.append(ip)
                if cobj is not None:
                    joined_objs.append(cobj)
            except Exception:
                pass

        if not input_peers:
            return "already", 0

        await client(JoinChatlistInviteRequest(slug=slug, peers=input_peers))
        for cobj in joined_objs:
            record_joined_channel(phone, cobj)
        return "joined", len(input_peers)
    except ChannelsTooMuchError:
        return "channels_full", 0
    except FloodWaitError:
        raise
    except Exception as e:
        logger.debug("Folder join failed (%s, %s): %s", slug, phone, e)
        return f"err:{type(e).__name__}", 0


async def join_single_channel(client: TelegramClient, phone: str, link: str) -> Tuple[str, int]:
    """
    Join a public channel, private invite link, or Telegram folder (t.me/addlist/...).
    Returns (status, newly_joined_count).
    """
    link = link.strip()
    if not link:
        return "empty", 0

    try:
        # 1. Telegram Folder invite (t.me/addlist/<slug>)
        folder = re.search(r"(?:t\.me|telegram\.me)/addlist/([A-Za-z0-9_-]+)", link, re.IGNORECASE)
        if folder:
            return await join_folder_link(client, phone, folder.group(1))

        # 2. Private invite link (t.me/+hash or t.me/joinchat/hash)
        priv = re.search(r"(?:t\.me|telegram\.me)/(?:\+|joinchat/)([A-Za-z0-9_-]+)", link, re.IGNORECASE)
        if priv:
            invite_hash = priv.group(1)
            updates = await client(ImportChatInviteRequest(invite_hash))
            chats = getattr(updates, "chats", []) or []
            if chats:
                record_joined_channel(phone, chats[0])
            return "joined", 1

        # 3. Public @username or t.me/username
        uname = (
            link.replace("https://t.me/", "")
            .replace("http://t.me/", "")
            .replace("https://telegram.me/", "")
            .replace("http://telegram.me/", "")
            .lstrip("@")
            .split("/")[0]
            .split("?")[0]
            .strip()
        )
        if not uname:
            return "invalid", 0
        entity = await client.get_entity(uname)
        if isinstance(entity, Channel) and not getattr(entity, "left", True):
            return "already", 0
        updates = await client(JoinChannelRequest(entity))
        chats = getattr(updates, "chats", []) or [entity]
        if chats:
            record_joined_channel(phone, chats[0])
        return "joined", 1
    except UserAlreadyParticipantError:
        return "already", 0
    except InviteRequestSentError:
        return "requested", 0
    except (InviteHashExpiredError, InviteHashInvalidError):
        return "invalid_invite", 0
    except ChannelsTooMuchError:
        return "channels_full", 0
    except FloodWaitError:
        raise
    except Exception as e:
        logger.debug("Join failed for %s (%s): %s", link, phone, e)
        return f"err:{type(e).__name__}", 0


def is_agree_button_text(raw_text: str) -> bool:
    """Return True if button text represents accepting Terms & Conditions (never Disagree/Decline)."""
    if not raw_text:
        return False
    norm = unicodedata.normalize("NFKC", raw_text).strip().lower()
    if any(neg in norm for neg in NEGATIVE_BUTTON_WORDS):
        return False
    return any(re.search(pat, norm) for pat in AUTO_AGREE_PATTERNS)


async def click_agree_button(
    client: TelegramClient,
    bot_username: str,
    limit: int = 4,
) -> Optional[str]:
    """Find and click a Terms & Conditions 'I Agree' / 'Accept' button if present."""
    msgs = await client.get_messages(bot_username, limit=limit)
    for msg in msgs:
        if not msg or getattr(msg, "out", False) or not msg.buttons:
            continue
        for row in msg.buttons:
            for btn in row:
                if getattr(btn, "url", None):
                    continue
                btext = (btn.text or "").strip()
                if is_agree_button_text(btext):
                    try:
                        await btn.click()
                    except BotResponseTimeoutError:
                        pass
                    except Exception as e:
                        logger.debug("Agree button click error (%s): %s", btext, e)
                    return btext
    return None


async def click_button_matching(
    client: TelegramClient,
    bot_username: str,
    keywords: List[str],
    limit: int = 5,
    send_text_fallback: bool = False,
) -> Optional[str]:
    """Find and click first inline/reply button matching any keyword."""
    msgs = await client.get_messages(bot_username, limit=limit)
    for msg in msgs:
        if not msg or getattr(msg, "out", False) or not msg.buttons:
            continue
        for row in msg.buttons:
            for btn in row:
                # Skip URL buttons
                if getattr(btn, "url", None):
                    continue
                btext = (btn.text or "").strip()
                btext_lower = unicodedata.normalize("NFKC", btext).lower()
                for kw in keywords:
                    if unicodedata.normalize("NFKC", kw).lower() in btext_lower:
                        try:
                            await btn.click()
                        except BotResponseTimeoutError:
                            pass
                        except Exception as e:
                            logger.debug("Button click error (%s): %s", btext, e)
                        return btext
    if send_text_fallback and keywords:
        await client.send_message(bot_username, keywords[0])
        return f"text:{keywords[0]}"
    return None


async def click_button_at_pos(
    client: TelegramClient, bot_username: str, row_idx: int, col_idx: int
) -> bool:
    msgs = await client.get_messages(bot_username, limit=5)
    for msg in msgs:
        if msg and msg.buttons:
            if 0 <= row_idx < len(msg.buttons) and 0 <= col_idx < len(msg.buttons[row_idx]):
                btn = msg.buttons[row_idx][col_idx]
                if not getattr(btn, "url", None):
                    try:
                        await btn.click()
                    except BotResponseTimeoutError:
                        pass
                    return True
    return False


def extract_math_answer(text: str) -> Optional[str]:
    """
    Safely parse simple math expressions like '6+4', '9 - 9 = ?', '3 × 4', '15 / 3'.
    Normalizes fancy Unicode bold/monospace/fullwidth digits automatically.
    """
    if not text:
        return None
    norm = unicodedata.normalize("NFKC", text)
    # Match integer binary arithmetic expressions while ignoring dates/URLs/IDs
    pattern = re.compile(
        r"(?<![A-Za-z0-9_./\-])(\d{1,4})\s*([+\-−–×xX*÷/])\s*(\d{1,4})(?![A-Za-z0-9_./\-])"
    )
    for m in pattern.finditer(norm):
        a = int(m.group(1))
        op = m.group(2)
        b = int(m.group(3))
        if op == "+":
            return str(a + b)
        if op in ("-", "−", "–"):
            return str(a - b)
        if op in ("*", "×", "x", "X"):
            return str(a * b)
        if op in ("/", "÷") and b != 0 and a % b == 0:
            return str(a // b)
    return None


def is_math_prompt_text(text: str) -> bool:
    """Return True if message text looks like a math verification/captcha prompt."""
    if not text:
        return False
    norm = unicodedata.normalize("NFKC", text).lower()
    if "= ?" in norm or "=?" in norm:
        return True
    return any(kw in norm for kw in MATH_PROMPT_KEYWORDS)


def has_numeric_option_buttons(msg: Any) -> bool:
    """Return True if message has 2+ non-URL buttons containing numeric choices."""
    if not msg or not getattr(msg, "buttons", None):
        return False
    num_btns = 0
    for row in msg.buttons:
        for btn in row:
            if getattr(btn, "url", None):
                continue
            btext = unicodedata.normalize("NFKC", (btn.text or "").strip())
            if re.search(r"\d+", btext):
                num_btns += 1
    return num_btns >= 2


async def solve_math_captcha(
    client: TelegramClient,
    bot_username: str,
    limit: int = 4,
    send_text_fallback: bool = False,
    auto_text_if_prompt: bool = True,
) -> Optional[str]:
    """
    Detect a math verification message from the bot:
    1. Click matching inline/reply button if numeric buttons exist.
    2. Otherwise automatically reply with the number if it's a math captcha prompt
       (e.g. 'SOLVE: 9 - 9 = ? TYPE ONLY THE NUMBER.') or send_text_fallback=True.
    """
    msgs = await client.get_messages(bot_username, limit=limit)
    for msg in msgs:
        if not msg or getattr(msg, "out", False):
            continue
        text = (msg.message or "").strip()
        ans = extract_math_answer(text)
        if ans is None:
            continue

        # 1. Prefer exact numeric match on inline/reply button
        if msg.buttons:
            # First pass: exact stripped text match (e.g. button "10")
            for row in msg.buttons:
                for btn in row:
                    if getattr(btn, "url", None):
                        continue
                    btext = unicodedata.normalize("NFKC", (btn.text or "").strip())
                    if btext == ans:
                        try:
                            await btn.click()
                        except BotResponseTimeoutError:
                            pass
                        except Exception as e:
                            logger.debug("Math button click error (%s): %s", btext, e)
                        return f"math:{ans}"

            # Second pass: button contains exact standalone number (e.g. "✅ 10")
            num_re = re.compile(rf"(?<!\d){re.escape(ans)}(?!\d)")
            for row in msg.buttons:
                for btn in row:
                    if getattr(btn, "url", None):
                        continue
                    btext = unicodedata.normalize("NFKC", (btn.text or "").strip())
                    if num_re.search(btext):
                        try:
                            await btn.click()
                        except BotResponseTimeoutError:
                            pass
                        except Exception as e:
                            logger.debug("Math button click error (%s): %s", btext, e)
                        return f"math:{ans}"

        # 2. Text-reply math captcha (no numeric option buttons -> type the answer directly)
        if send_text_fallback or (
            auto_text_if_prompt
            and not has_numeric_option_buttons(msg)
            and is_math_prompt_text(text)
        ):
            await client.send_message(bot_username, ans)
            return f"math_text:{ans}"
    return None


def is_image_message(msg: Any) -> bool:
    if not msg:
        return False
    if getattr(msg, "photo", None):
        return True
    file_obj = getattr(msg, "file", None)
    if file_obj and (getattr(file_obj, "mime_type", "") or "").startswith("image/"):
        return True
    return False


def has_callback_buttons(msg: Any) -> bool:
    if not msg or not getattr(msg, "buttons", None):
        return False
    for row in msg.buttons:
        for btn in row:
            if not getattr(btn, "url", None):
                return True
    return False


def find_captcha_message(messages: list, force: bool = False) -> Optional[Any]:
    """Find an incoming image captcha message (or any interactive message if force=True)."""
    for msg in messages:
        if not msg or getattr(msg, "out", False):
            continue
        has_img = is_image_message(msg)
        text = (msg.message or "").strip()
        text_lower = unicodedata.normalize("NFKC", text).lower()

        if force:
            if has_img or has_callback_buttons(msg) or text:
                return msg
            continue

        if not has_img:
            continue

        # If caption already contains a solvable text math equation, let solve_math_captcha handle it
        if extract_math_answer(text) is not None:
            continue

        # Strict check: only relay genuine image captchas (never welcome/menu banners)
        if any(kw in text_lower for kw in CAPTCHA_KEYWORDS):
            return msg
    return None


async def relay_captcha_to_admin(
    bot,
    admin_chat_id: int,
    client: TelegramClient,
    bot_username: str,
    acc_label: str,
    msg: Any,
    cancel_event: Optional[asyncio.Event] = None,
    timeout: int = 120,
) -> Optional[str]:
    """
    Forwards an image/button captcha from target bot to admin chat,
    waits for admin to tap a mirrored button or reply with text, and submits it.
    """
    global ACTIVE_CAPTCHA_RELAY
    if not bot or not admin_chat_id or not msg:
        return None

    token = uuid.uuid4().hex[:6]
    kb_rows = []
    if getattr(msg, "buttons", None):
        for r_idx, row in enumerate(msg.buttons):
            out_row = []
            for c_idx, btn in enumerate(row):
                if getattr(btn, "url", None):
                    continue
                btext = (btn.text or "Option").strip()[:40]
                out_row.append(
                    InlineKeyboardButton(btext, callback_data=f"cap_btn:{token}:{r_idx}:{c_idx}")
                )
            if out_row:
                kb_rows.append(out_row)

    kb_rows.append([InlineKeyboardButton("⏭ Skip Captcha", callback_data=f"cap_skip:{token}")])
    markup = InlineKeyboardMarkup(kb_rows)

    snippet = (msg.message or "").strip()[:350]
    caption = (
        f"🖼 <b>{BRAND_NAME} • Captcha Relay</b>\n"
        f"👤 Account: <b>{escape_html(acc_label)}</b>\n"
        f"🤖 Bot: <b>@{escape_html(bot_username)}</b>\n"
    )
    if snippet:
        caption += f"💬 <i>{escape_html(snippet)}</i>\n"
    caption += (
        f"\n👇 Neeche <b>button dabao</b> YA <b>captcha text type karke bhejo</b> "
        f"(<code>{timeout}s</code> timeout)."
    )

    sent_msg = None
    is_photo = False
    try:
        if is_image_message(msg):
            img_bytes = await client.download_media(msg, bytes)
            if img_bytes:
                bio = io.BytesIO(img_bytes)
                bio.name = "captcha.jpg"
                sent_msg = await bot.send_photo(
                    chat_id=admin_chat_id,
                    photo=bio,
                    caption=caption[:1000],
                    parse_mode=ParseMode.HTML,
                    reply_markup=markup,
                )
                is_photo = True
        if sent_msg is None:
            sent_msg = await bot.send_message(
                chat_id=admin_chat_id,
                text=caption,
                parse_mode=ParseMode.HTML,
                reply_markup=markup,
                disable_web_page_preview=True,
            )
    except Exception as e:
        logger.warning("Captcha relay send failed: %s", e)
        return None

    ev = asyncio.Event()
    ACTIVE_CAPTCHA_RELAY = {
        "token": token,
        "event": ev,
        "answer_type": None,
        "answer_val": None,
        "admin_chat_id": admin_chat_id,
        "msg_id": sent_msg.message_id,
        "is_photo": is_photo,
    }

    async def clear_relay_markup(note: str):
        try:
            await bot.edit_message_reply_markup(
                chat_id=admin_chat_id, message_id=sent_msg.message_id, reply_markup=None
            )
        except Exception:
            pass
        try:
            if is_photo:
                await bot.edit_message_caption(
                    chat_id=admin_chat_id,
                    message_id=sent_msg.message_id,
                    caption=f"{caption[:850]}\n\n<b>{escape_html(note)}</b>",
                    parse_mode=ParseMode.HTML,
                )
            else:
                await safe_edit_text(
                    bot,
                    admin_chat_id,
                    sent_msg.message_id,
                    f"{caption}\n\n<b>{escape_html(note)}</b>",
                    None,
                )
        except Exception:
            pass

    try:
        deadline = time.time() + max(15, int(timeout))
        while not ev.is_set():
            if cancel_event and cancel_event.is_set():
                await clear_relay_markup("🛑 Task stopped.")
                return "captcha:stopped"
            if time.time() >= deadline:
                await clear_relay_markup("⏱ Captcha timeout — auto-skipped.")
                return "captcha:timeout"
            try:
                await asyncio.wait_for(ev.wait(), timeout=1.0)
            except asyncio.TimeoutError:
                continue

        ans_type = ACTIVE_CAPTCHA_RELAY.get("answer_type")
        ans_val = ACTIVE_CAPTCHA_RELAY.get("answer_val")

        if ans_type == "btn" and isinstance(ans_val, tuple):
            r_idx, c_idx = ans_val
            try:
                btn = msg.buttons[r_idx][c_idx]
                btext = (btn.text or "").strip()
                try:
                    await btn.click()
                except BotResponseTimeoutError:
                    pass
                await clear_relay_markup(f"✅ Clicked: {btext}")
                return f"captcha:{btext[:20]}"
            except Exception as e:
                await clear_relay_markup(f"❌ Click error: {e}")
                return "captcha:err"

        if ans_type == "text" and ans_val:
            await client.send_message(bot_username, str(ans_val))
            await clear_relay_markup(f"✅ Sent: {ans_val}")
            return "captcha:sent"

        await clear_relay_markup("⏭ Captcha skipped by admin.")
        return "captcha:skipped"
    finally:
        ACTIVE_CAPTCHA_RELAY = None


async def send_bot_start(
    client: TelegramClient, bot_username: str, ref_code: str, start_mode: str = "message"
) -> None:
    """Send /start <ref_code> either as text message or official StartBotRequest deep-link."""
    start_cmd = f"/start {ref_code}" if ref_code else "/start"
    if start_mode == "deep_link" and ref_code:
        try:
            bot_entity = await client.get_input_entity(bot_username)
            await client(
                StartBotRequest(
                    bot=bot_entity,
                    peer=bot_entity,
                    start_param=ref_code,
                )
            )
            return
        except Exception as e:
            logger.debug("StartBotRequest fallback to /start text (%s): %s", bot_username, e)
    await client.send_message(bot_username, start_cmd)


async def run_refer_for_account(
    acc: Dict[str, Any],
    bot_username: str,
    ref_code: str,
    manual_channels: List[str],
    recipe: Optional[Dict[str, Any]],
    bot: Any = None,
    admin_chat_id: Optional[int] = None,
    cancel_event: Optional[asyncio.Event] = None,
) -> Tuple[str, str]:
    """
    Executes referral on a single account.
    Returns (status, detail) where status in {"success", "skipped", "failed", "flood"}.
    """
    phone = acc["phone"]
    acc_label = acc.get("name") or phone
    client = TelegramClient(StringSession(acc["session"]), API_ID, API_HASH)
    await client.connect()
    try:
        if not await client.is_user_authorized():
            acc["status"] = "Logged Out"
            return "failed", "Session logged out"

        acc["status"] = "Active"
        start_mode = (recipe.get("start_mode", "message") if recipe else "message").lower().strip()
        await send_bot_start(client, bot_username, ref_code, start_mode=start_mode)

        start_wait = float(recipe.get("start_wait", 0)) if recipe else 0
        if start_wait > 0:
            await asyncio.sleep(min(20.0, max(1.0, start_wait)))
        else:
            await asyncio.sleep(random.uniform(3.0, 5.0))

        joined_count = 0
        actions_done: List[str] = []

        if recipe:
            # --- SAVED FORMAT RECIPE MODE ---
            channels_to_join = list(recipe.get("channels", [])) + list(manual_channels)
            if recipe.get("auto_detect_channels", False):
                msgs = await client.get_messages(bot_username, limit=4)
                detected = extract_channels_from_messages(msgs, bot_username)
                for ch in detected:
                    if ch not in channels_to_join:
                        channels_to_join.append(ch)

            for ch in channels_to_join:
                res, cnt = await join_single_channel(client, phone, ch)
                if res == "joined":
                    joined_count += cnt
                elif res == "channels_full":
                    return "failed", "Account channel limit full (Leave Channels run karo)"
                await asyncio.sleep(random.uniform(1.8, 3.5))

            for step in recipe.get("steps", []):
                if cancel_event and cancel_event.is_set():
                    break
                action = (step.get("action") or "").lower().strip()
                if action == "wait":
                    secs = min(30, max(1, float(step.get("seconds", 2))))
                    await asyncio.sleep(secs)
                elif action == "join_channels":
                    for ch in step.get("channels", []):
                        res, cnt = await join_single_channel(client, phone, ch)
                        if res == "joined":
                            joined_count += cnt
                        elif res == "channels_full":
                            return "failed", "Account channel limit full (Leave Channels run karo)"
                        await asyncio.sleep(random.uniform(1.5, 3.0))
                elif action == "auto_join":
                    msgs = await client.get_messages(bot_username, limit=4)
                    for ch in extract_channels_from_messages(msgs, bot_username):
                        res, cnt = await join_single_channel(client, phone, ch)
                        if res == "joined":
                            joined_count += cnt
                        elif res == "channels_full":
                            return "failed", "Account channel limit full (Leave Channels run karo)"
                        await asyncio.sleep(random.uniform(1.5, 3.0))
                elif action == "click_text":
                    target_text = str(step.get("text", "")).strip()
                    if target_text:
                        clicked = await click_button_matching(
                            client,
                            bot_username,
                            [target_text],
                            send_text_fallback=bool(step.get("fallback_send", False)),
                        )
                        if clicked:
                            actions_done.append(f"clicked:{clicked}")
                        await asyncio.sleep(random.uniform(2.0, 3.5))
                elif action == "click_any":
                    kws = [str(k).strip() for k in (step.get("keywords") or AUTO_VERIFY_KEYWORDS) if str(k).strip()]
                    if kws:
                        clicked = await click_button_matching(
                            client,
                            bot_username,
                            kws,
                            send_text_fallback=bool(step.get("fallback_send", False)),
                        )
                        if clicked:
                            actions_done.append(f"clicked:{clicked}")
                        await asyncio.sleep(random.uniform(2.0, 3.5))
                elif action == "click_pos":
                    ok = await click_button_at_pos(
                        client,
                        bot_username,
                        int(step.get("row", 0)),
                        int(step.get("col", 0)),
                    )
                    if ok:
                        actions_done.append("clicked_pos")
                    await asyncio.sleep(random.uniform(2.0, 3.5))
                elif action == "send_text":
                    txt = str(step.get("text", "")).strip()
                    if txt:
                        await client.send_message(bot_username, txt)
                        actions_done.append("sent_text")
                        await asyncio.sleep(random.uniform(2.0, 3.5))
                elif action == "send_start":
                    await send_bot_start(client, bot_username, ref_code, start_mode=start_mode)
                    actions_done.append("re-start")
                    await asyncio.sleep(random.uniform(2.5, 4.0))
                elif action == "solve_math":
                    solved = await solve_math_captcha(
                        client,
                        bot_username,
                        send_text_fallback=bool(step.get("fallback_send", False)),
                    )
                    if solved:
                        actions_done.append(solved)
                    await asyncio.sleep(random.uniform(2.5, 4.0))
                elif action == "agree_terms":
                    agreed = await click_agree_button(client, bot_username, limit=4)
                    if agreed:
                        actions_done.append(f"agreed:{agreed[:18]}")
                    await asyncio.sleep(random.uniform(2.0, 3.5))
                elif action == "relay_captcha":
                    msgs_cap = await client.get_messages(bot_username, limit=3)
                    cap_msg = find_captcha_message(msgs_cap, force=True)
                    if cap_msg and bot and admin_chat_id:
                        cap_res = await relay_captcha_to_admin(
                            bot=bot,
                            admin_chat_id=admin_chat_id,
                            client=client,
                            bot_username=bot_username,
                            acc_label=acc_label,
                            msg=cap_msg,
                            cancel_event=cancel_event,
                            timeout=int(step.get("timeout", 120)),
                        )
                        if cap_res:
                            actions_done.append(cap_res)
                        await asyncio.sleep(random.uniform(2.5, 4.0))
        else:
            # --- SMART AUTO-DETECT MODE ---
            # 0. Terms & Conditions / I Agree right after /start
            agreed_pre = await click_agree_button(client, bot_username, limit=4)
            if agreed_pre:
                actions_done.append(f"agreed:{agreed_pre[:18]}")
                await asyncio.sleep(random.uniform(2.5, 4.0))

            # 1. Math verification right after /start or T&C (button or text-reply)
            solved_math = await solve_math_captcha(client, bot_username, limit=4)
            if solved_math:
                actions_done.append(solved_math)
                await asyncio.sleep(random.uniform(2.5, 4.0))
                # Check if T&C appeared right after solving math
                agreed_mid = await click_agree_button(client, bot_username, limit=3)
                if agreed_mid:
                    actions_done.append(f"agreed:{agreed_mid[:18]}")
                    await asyncio.sleep(random.uniform(2.0, 3.5))

            # 2. Image Captcha Admin Relay (if enabled & genuine image captcha detected)
            if DB["settings"].get("captcha_relay", True) and bot and admin_chat_id and not solved_math:
                msgs_pre = await client.get_messages(bot_username, limit=3)
                cap_msg = find_captcha_message(msgs_pre, force=False)
                if cap_msg:
                    cap_res = await relay_captcha_to_admin(
                        bot=bot,
                        admin_chat_id=admin_chat_id,
                        client=client,
                        bot_username=bot_username,
                        acc_label=acc_label,
                        msg=cap_msg,
                        cancel_event=cancel_event,
                        timeout=120,
                    )
                    if cap_res:
                        actions_done.append(cap_res)
                    await asyncio.sleep(random.uniform(2.5, 4.0))

            # 3. Detect & join force-join channels + Telegram folders (t.me/addlist/...)
            msgs = await client.get_messages(bot_username, limit=4)
            channels_to_join = list(manual_channels)
            for ch in extract_channels_from_messages(msgs, bot_username):
                if ch not in channels_to_join:
                    channels_to_join.append(ch)

            for ch in channels_to_join:
                res, cnt = await join_single_channel(client, phone, ch)
                if res == "joined":
                    joined_count += cnt
                elif res == "channels_full":
                    return "failed", "Account channel limit full"
                await asyncio.sleep(random.uniform(1.8, 3.5))

            # 4. Click Verify/Joined button (or I Agree if T&C shown with/after channels)
            clicked = await click_button_matching(client, bot_username, AUTO_VERIFY_KEYWORDS)
            if clicked:
                actions_done.append(f"clicked:{clicked}")
                await asyncio.sleep(random.uniform(2.5, 4.0))

                # Post-verify T&C check (e.g. Join -> Verify -> Accept Terms)
                agreed_post = await click_agree_button(client, bot_username, limit=3)
                if agreed_post:
                    actions_done.append(f"agreed:{agreed_post[:18]}")
                    await asyncio.sleep(random.uniform(2.0, 3.5))

                # Post-verify math captcha check
                solved_math2 = await solve_math_captcha(client, bot_username, limit=3)
                if solved_math2:
                    actions_done.append(solved_math2)
                    await asyncio.sleep(random.uniform(2.5, 4.0))

                # Post-verify image captcha relay check
                if DB["settings"].get("captcha_relay", True) and bot and admin_chat_id and not solved_math2:
                    msgs_post_cap = await client.get_messages(bot_username, limit=2)
                    cap_msg2 = find_captcha_message(msgs_post_cap, force=False)
                    if cap_msg2:
                        cap_res2 = await relay_captcha_to_admin(
                            bot=bot,
                            admin_chat_id=admin_chat_id,
                            client=client,
                            bot_username=bot_username,
                            acc_label=acc_label,
                            msg=cap_msg2,
                            cancel_event=cancel_event,
                            timeout=120,
                        )
                        if cap_res2:
                            actions_done.append(cap_res2)
                        await asyncio.sleep(random.uniform(2.5, 4.0))

                # Second pass in case a second channel/folder/verify screen appeared
                msgs2 = await client.get_messages(bot_username, limit=2)
                extra_ch = extract_channels_from_messages(msgs2, bot_username)
                new_extra = [c for c in extra_ch if c not in channels_to_join]
                if new_extra:
                    for ch in new_extra:
                        res, cnt = await join_single_channel(client, phone, ch)
                        if res == "joined":
                            joined_count += cnt
                        await asyncio.sleep(random.uniform(1.5, 3.0))
                    clicked2 = await click_button_matching(client, bot_username, AUTO_VERIFY_KEYWORDS)
                    if clicked2:
                        actions_done.append(f"clicked2:{clicked2}")
                        await asyncio.sleep(random.uniform(2.0, 3.0))
                        agreed_final = await click_agree_button(client, bot_username, limit=2)
                        if agreed_final:
                            actions_done.append(f"agreed:{agreed_final[:18]}")
            else:
                # Fallback: if no verify button existed, check if a post-join T&C agree button appeared
                agreed_post_only = await click_agree_button(client, bot_username, limit=3)
                if agreed_post_only:
                    actions_done.append(f"agreed:{agreed_post_only[:18]}")
                    await asyncio.sleep(random.uniform(2.0, 3.5))

        # Record referral history
        bot_key = bot_username.lower().lstrip("@")
        hist = DB["refer_history"].setdefault(bot_key, [])
        if phone not in hist:
            hist.append(phone)
        DB["meta"]["total_refers_done"] = DB["meta"].get("total_refers_done", 0) + 1

        detail = f"Joined: {joined_count}"
        if actions_done:
            detail += f" | {', '.join(actions_done[:3])}"
        return "success", detail

    except FloodWaitError as e:
        return "flood", f"FloodWait {e.seconds}s (auto-skipped)"
    except (AuthKeyUnregisteredError, UserDeactivatedBanError, UserDeactivatedError):
        acc["status"] = "Dead/Banned"
        return "failed", "Account dead/logged out"
    except Exception as e:
        return "failed", f"{type(e).__name__}: {str(e)[:60]}"
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass


async def leave_channels_for_account(
    acc: Dict[str, Any], cancel_event: asyncio.Event
) -> Tuple[int, int]:
    """Leave all tracked bot-joined channels for one account. Returns (left_ok, failed)."""
    phone = acc["phone"]
    tracked = list(DB["joined_channels"].get(phone, []))
    if not tracked:
        return 0, 0

    left_ok = 0
    failed = 0
    remaining: List[Dict[str, Any]] = []

    client = TelegramClient(StringSession(acc["session"]), API_ID, API_HASH)
    await client.connect()
    try:
        if not await client.is_user_authorized():
            return 0, len(tracked)

        for idx, ch in enumerate(tracked):
            if cancel_event.is_set():
                remaining.extend(tracked[idx:])
                break

            try:
                ch_id = ch["id"]
                ch_type = ch.get("type", "channel")
                access_hash = ch.get("access_hash")
                username = ch.get("username")

                if ch_type == "channel":
                    peer = None
                    if access_hash is not None:
                        peer = InputPeerChannel(int(ch_id), int(access_hash))
                    elif username:
                        peer = await client.get_entity(username)
                    else:
                        async for dlg in client.iter_dialogs(limit=150):
                            if getattr(dlg.entity, "id", None) == ch_id:
                                peer = dlg.entity
                                break
                    if peer is not None:
                        await client(LeaveChannelRequest(peer))
                    left_ok += 1
                else:
                    await client(DeleteChatUserRequest(chat_id=int(ch_id), user_id=InputUserSelf()))
                    left_ok += 1
            except FloodWaitError as e:
                logger.warning("Leave FloodWait %ss on %s", e.seconds, phone)
                remaining.extend(tracked[idx:])
                failed += len(tracked) - idx
                break
            except Exception as e:
                err_str = str(e).upper()
                # If already left / not participant / invalid channel, remove from tracker
                if any(
                    k in err_str
                    for k in ("USER_NOT_PARTICIPANT", "CHANNEL_INVALID", "CHANNEL_PRIVATE", "PEER_ID_INVALID")
                ):
                    left_ok += 1
                else:
                    failed += 1
                    remaining.append(ch)
            await asyncio.sleep(random.uniform(1.5, 3.0))

        DB["joined_channels"][phone] = remaining
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass

    return left_ok, failed


# =============================================================================
# BACKGROUND TASK QUEUE WORKER
# =============================================================================

async def safe_edit_text(bot, chat_id: int, message_id: int, text: str, reply_markup=None):
    try:
        await bot.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text=text,
            parse_mode=ParseMode.HTML,
            reply_markup=reply_markup,
            disable_web_page_preview=True,
        )
    except BadRequest as e:
        if "message is not modified" not in str(e).lower():
            logger.debug("Edit failed: %s", e)
    except Exception as e:
        logger.debug("Edit failed: %s", e)


async def execute_refer_task(bot, task: Dict[str, Any], cancel_event: asyncio.Event):
    bot_username = task["bot_username"]
    ref_code = task["ref_code"]
    req_id = task["req_id"]
    target_count = task["count"]
    manual_channels = task.get("manual_channels", [])
    requester_id = task.get("requester_id")
    admin_chat_id = task["admin_chat_id"]

    bot_key = bot_username.lower().lstrip("@")
    recipe = DB["formats"].get(bot_key)
    mode_label = f"Saved Format ({recipe.get('note', 'Custom')[:30]})" if recipe else "Smart Auto-Detect"

    accounts = list(DB["accounts"])[:target_count]
    total = len(accounts)

    if total == 0:
        await bot.send_message(admin_chat_id, "❌ Koi account added nahi hai! Pehle 👥 Accounts se add karo.")
        return

    stop_kb = InlineKeyboardMarkup([[InlineKeyboardButton("🛑 Stop Task", callback_data=f"stop_task:{req_id}")]])
    progress_msg = await bot.send_message(
        chat_id=admin_chat_id,
        text=(
            f"⚡ <b>{BRAND_NAME} • Running Task</b> <code>{req_id}</code>\n"
            f"🤖 Bot: @{escape_html(bot_username)}\n"
            f"🔑 Ref: <code>{escape_html(ref_code)}</code>\n"
            f"📋 Mode: {escape_html(mode_label)}\n\n"
            f"⏳ Starting 0/{total}..."
        ),
        parse_mode=ParseMode.HTML,
        reply_markup=stop_kb,
    )

    success = 0
    skipped = 0
    failed = 0
    logs: List[str] = []
    skip_dup = DB["settings"].get("skip_duplicates", True)
    d_min = DB["settings"].get("delay_min", 15)
    d_max = DB["settings"].get("delay_max", 30)

    for idx, acc in enumerate(accounts, start=1):
        if cancel_event.is_set():
            logs.append("🛑 Admin ne task beech me rok diya.")
            break

        label = acc.get("name") or acc["phone"]

        # Duplicate check
        if skip_dup and acc["phone"] in DB["refer_history"].get(bot_key, []):
            skipped += 1
            logs.append(f"⏭ {label}: Already referred")
        else:
            status, detail = await run_refer_for_account(
                acc,
                bot_username,
                ref_code,
                manual_channels,
                recipe,
                bot=bot,
                admin_chat_id=admin_chat_id,
                cancel_event=cancel_event,
            )
            if status == "success":
                success += 1
                logs.append(f"✅ {label}: {detail}")
            elif status == "flood":
                skipped += 1
                logs.append(f"⏳ {label}: {detail}")
            else:
                failed += 1
                logs.append(f"❌ {label}: {detail}")

        # Build live update
        recent_logs = "\n".join(escape_html(line) for line in logs[-6:])
        wait_note = ""
        delay = 0
        if idx < total and not cancel_event.is_set():
            delay = random.randint(min(d_min, d_max), max(d_min, d_max))
            wait_note = f"\n⏳ Next account in {delay}s..."

        await safe_edit_text(
            bot,
            admin_chat_id,
            progress_msg.message_id,
            text=(
                f"⚡ <b>{BRAND_NAME} • Running Task</b> <code>{req_id}</code>\n"
                f"🤖 Bot: @{escape_html(bot_username)} | Mode: {escape_html(mode_label)}\n\n"
                f"📊 Progress: <b>{idx}/{total}</b>\n"
                f"✅ Success: <b>{success}</b> | ⏭ Skipped: <b>{skipped}</b> | ❌ Failed: <b>{failed}</b>\n\n"
                f"<b>Recent Logs:</b>\n{recent_logs}{wait_note}"
            ),
            reply_markup=stop_kb,
        )

        # Sleep in 1s chunks so Stop button reacts instantly
        for _ in range(delay):
            if cancel_event.is_set():
                break
            await asyncio.sleep(1)

    # Save DB after task
    await save_db(bot)

    final_tag = "🛑 Task Stopped" if cancel_event.is_set() else "✅ Task Completed"
    all_logs = "\n".join(escape_html(line) for line in logs[-12:])
    await safe_edit_text(
        bot,
        admin_chat_id,
        progress_msg.message_id,
        text=(
            f"⚡ <b>{BRAND_NAME}</b> — <b>{final_tag}</b> (<code>{req_id}</code>)\n"
            f"🤖 Bot: @{escape_html(bot_username)}\n"
            f"🔑 Ref: <code>{escape_html(ref_code)}</code>\n\n"
            f"📊 Total: <b>{total}</b> | ✅ Success: <b>{success}</b> | "
            f"⏭ Skipped: <b>{skipped}</b> | ❌ Failed: <b>{failed}</b>\n"
            f"🧹 Tracked Channels (all accs): <b>{total_tracked_channels()}</b>\n\n"
            f"<b>Logs:</b>\n{all_logs}\n\n"
            f"{BRAND_CREDIT_HTML}"
        ),
        reply_markup=None,
    )

    # Notify original user if submitted by non-admin
    if requester_id and not is_admin(requester_id):
        try:
            await bot.send_message(
                chat_id=requester_id,
                text=(
                    f"✅ Tumhara referral request <code>{req_id}</code> complete ho gaya!\n"
                    f"🤖 Bot: @{escape_html(bot_username)}\n"
                    f"📊 Completed: <b>{success}/{total}</b>\n\n"
                    f"{BRAND_CREDIT_HTML}"
                ),
                disable_web_page_preview=True,
                parse_mode=ParseMode.HTML,
            )
        except Exception:
            pass


async def execute_leave_task(bot, task: Dict[str, Any], cancel_event: asyncio.Event):
    admin_chat_id = task["admin_chat_id"]
    target_phone = task.get("target_phone")  # None means all accounts
    req_id = task["req_id"]

    if target_phone:
        accounts = [a for a in DB["accounts"] if a["phone"] == target_phone]
    else:
        accounts = [a for a in DB["accounts"] if DB["joined_channels"].get(a["phone"])]

    if not accounts:
        await bot.send_message(admin_chat_id, "✨ Koi tracked bot-joined channel nahi bacha hai!")
        return

    stop_kb = InlineKeyboardMarkup([[InlineKeyboardButton("🛑 Stop Leave", callback_data=f"stop_task:{req_id}")]])
    msg = await bot.send_message(
        chat_id=admin_chat_id,
        text=f"🧹 <b>Leaving Bot-Joined Channels...</b>\nAccounts to clean: {len(accounts)}",
        parse_mode=ParseMode.HTML,
        reply_markup=stop_kb,
    )

    total_left = 0
    total_fail = 0
    lines: List[str] = []

    for idx, acc in enumerate(accounts, start=1):
        if cancel_event.is_set():
            lines.append("🛑 Stopped by admin.")
            break
        left_ok, fail_cnt = await leave_channels_for_account(acc, cancel_event)
        total_left += left_ok
        total_fail += fail_cnt
        label = acc.get("name") or acc["phone"]
        lines.append(f"• {label}: Left {left_ok} | Failed {fail_cnt}")

        await safe_edit_text(
            bot,
            admin_chat_id,
            msg.message_id,
            text=(
                f"🧹 <b>Leaving Channels</b> ({idx}/{len(accounts)})\n"
                f"✅ Left: <b>{total_left}</b> | ❌ Failed: <b>{total_fail}</b>\n\n"
                + "\n".join(escape_html(x) for x in lines[-8:])
            ),
            reply_markup=stop_kb,
        )
        await asyncio.sleep(2)

    await save_db(bot)
    await safe_edit_text(
        bot,
        admin_chat_id,
        msg.message_id,
        text=(
            f"⚡ <b>{BRAND_NAME}</b> — <b>{'🛑 Leave Stopped' if cancel_event.is_set() else '✅ Cleanup Completed'}</b>\n"
            f"✅ Channels Left: <b>{total_left}</b> | ❌ Failed: <b>{total_fail}</b>\n"
            f"📌 Remaining Tracked: <b>{total_tracked_channels()}</b>\n\n"
            + "\n".join(escape_html(x) for x in lines[-12:])
        ),
        reply_markup=None,
    )


async def queue_worker(app: Application):
    global ACTIVE_TASK, ACTIVE_CANCEL_EVENT
    logger.info("Queue worker started.")
    while True:
        task = await TASK_QUEUE.get()
        if task is None:
            TASK_QUEUE.task_done()
            break

        if task in QUEUED_TASKS:
            QUEUED_TASKS.remove(task)

        ACTIVE_TASK = task
        ACTIVE_CANCEL_EVENT = asyncio.Event()
        try:
            if task["type"] == "refer":
                await execute_refer_task(app.bot, task, ACTIVE_CANCEL_EVENT)
            elif task["type"] == "leave":
                await execute_leave_task(app.bot, task, ACTIVE_CANCEL_EVENT)
        except Exception as e:
            logger.exception("Task execution error: %s", e)
            try:
                await app.bot.send_message(
                    task["admin_chat_id"], f"❌ Task error ({task.get('req_id')}): {e}"
                )
            except Exception:
                pass
        finally:
            ACTIVE_TASK = None
            ACTIVE_CANCEL_EVENT = None
            TASK_QUEUE.task_done()


def enqueue_task(task: Dict[str, Any]) -> int:
    QUEUED_TASKS.append(task)
    TASK_QUEUE.put_nowait(task)
    return len(QUEUED_TASKS) + (1 if ACTIVE_TASK else 0)


# =============================================================================
# GITHUB ACTIONS 24/7 AUTO-HANDOFF
# =============================================================================

async def trigger_next_github_run() -> Tuple[bool, str]:
    if not GH_PAT or not GITHUB_REPOSITORY:
        return False, "GH_PAT ya GITHUB_REPOSITORY missing hai."

    url = f"https://api.github.com/repos/{GITHUB_REPOSITORY}/actions/workflows/{WORKFLOW_FILE}/dispatches"
    headers = {
        "Authorization": f"Bearer {GH_PAT}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    payload = {"ref": GITHUB_BRANCH}

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(url, headers=headers, json=payload, timeout=20) as resp:
                if resp.status in (200, 201, 204):
                    return True, "Triggered successfully"
                txt = await resp.text()
                return False, f"HTTP {resp.status}: {txt[:180]}"
    except Exception as e:
        return False, str(e)


async def handoff_watchdog(app: Application):
    """Triggers graceful handoff right before GitHub Actions 6-hour limit."""
    global HANDOFF_IN_PROGRESS
    if not (GH_PAT and GITHUB_REPOSITORY):
        logger.info("Local mode detected (no GH_PAT/GITHUB_REPOSITORY). Handoff timer disabled.")
        return

    target_seconds = max(300, RUN_DURATION_MINUTES * 60)
    logger.info("6h Auto-Handoff watchdog armed for %d minutes.", RUN_DURATION_MINUTES)

    while not SHUTDOWN_EVENT.is_set():
        elapsed = time.time() - START_TIME
        if elapsed >= target_seconds:
            logger.info("Run duration limit reached. Starting graceful handoff...")
            HANDOFF_IN_PROGRESS = True
            SHUTDOWN_EVENT.set()
            break
        await asyncio.sleep(15)


# =============================================================================
# ADMIN PANELS & VIEWS
# =============================================================================

async def show_accounts_panel(bot, chat_id: int, message_id: Optional[int] = None):
    accs = DB["accounts"]
    lines = [f"⚡ <b>{BRAND_NAME}</b> • 👥 <b>Connected Accounts ({len(accs)})</b>\n"]
    if not accs:
        lines.append("Abhi koi account added nahi hai. Neeche <b>➕ Add Account</b> dabao.")
    else:
        for i, a in enumerate(accs, start=1):
            jc = len(DB["joined_channels"].get(a["phone"], []))
            st = a.get("status", "Active")
            icon = "🟢" if st == "Active" else "🔴"
            lines.append(
                f"{i}. {icon} <b>{escape_html(a.get('name', 'User'))}</b> "
                f"(<code>{escape_html(a['phone'])}</code>) — {st} | 📢 {jc}"
            )

    kb = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("➕ Add Account", callback_data="acc_add"),
                InlineKeyboardButton("🩺 Health Check", callback_data="acc_health"),
            ],
            [InlineKeyboardButton("🗑 Remove Account", callback_data="acc_remove_menu")],
        ]
    )
    text = "\n".join(lines)
    if message_id:
        await safe_edit_text(bot, chat_id, message_id, text, kb)
    else:
        await bot.send_message(chat_id, text, parse_mode=ParseMode.HTML, reply_markup=kb)


async def show_leave_panel(bot, chat_id: int, message_id: Optional[int] = None):
    total = total_tracked_channels()
    lines = [
        f"⚡ <b>{BRAND_NAME}</b> • 🧹 <b>Channel Cleanup</b>",
        f"Total tracked bot-joined channels: <b>{total}</b>",
        "<i>(Sirf wahi channels leave honge jo is bot ne join kiye hain — personal channels safe rahenge.)</i>\n",
    ]
    for a in DB["accounts"]:
        cnt = len(DB["joined_channels"].get(a["phone"], []))
        if cnt > 0:
            lines.append(f"• {escape_html(a.get('name', a['phone']))}: <b>{cnt}</b> channels")

    if total == 0:
        lines.append("✨ Sab clean hai! Koi pending channel nahi hai.")

    kb = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(f"🧹 Leave All ({total})", callback_data="leave_all")],
            [
                InlineKeyboardButton("👤 Leave by Account", callback_data="leave_by_acc"),
                InlineKeyboardButton("🗑 Clear List Only", callback_data="leave_clear_only"),
            ],
        ]
    )
    text = "\n".join(lines)
    if message_id:
        await safe_edit_text(bot, chat_id, message_id, text, kb)
    else:
        await bot.send_message(chat_id, text, parse_mode=ParseMode.HTML, reply_markup=kb)


async def show_formats_panel(bot, chat_id: int, message_id: Optional[int] = None):
    fmts = DB["formats"]
    lines = [
        f"⚡ <b>{BRAND_NAME}</b> • ⚙️ <b>Saved Bot Formats ({len(fmts)})</b>",
        "Kisi bhi naye bot ka JSON recipe paste karke bina code edit kiye format save kar sakte ho.\n",
    ]
    buttons = []
    if not fmts:
        lines.append("Abhi koi custom format saved nahi hai (Smart Auto-Detect default chalta hai).")
    else:
        for bname, rec in fmts.items():
            note = rec.get("note", "Custom format")
            lines.append(f"• <b>@{escape_html(bname)}</b> — {escape_html(note)}")
            buttons.append(
                [
                    InlineKeyboardButton(f"👁 @{bname}", callback_data=f"fmt_view:{bname}"),
                    InlineKeyboardButton("🗑 Delete", callback_data=f"fmt_del:{bname}"),
                ]
            )

    buttons.insert(
        0,
        [
            InlineKeyboardButton("➕ Add / Update Format", callback_data="fmt_add"),
            InlineKeyboardButton("📖 Recipe Guide", callback_data="fmt_guide"),
        ],
    )
    kb = InlineKeyboardMarkup(buttons)
    text = "\n".join(lines)
    if message_id:
        await safe_edit_text(bot, chat_id, message_id, text, kb)
    else:
        await bot.send_message(chat_id, text, parse_mode=ParseMode.HTML, reply_markup=kb)


async def show_status_panel(bot, chat_id: int):
    uptime = time.time() - START_TIME
    if GH_PAT and GITHUB_REPOSITORY:
        rem = max(0, RUN_DURATION_MINUTES * 60 - uptime)
        restart_info = f"Next 6h auto-handoff in: <b>{format_duration(rem)}</b>"
    else:
        restart_info = "Mode: <b>Local / Continuous</b>"

    active_str = "Idle"
    if ACTIVE_TASK:
        active_str = f"{ACTIVE_TASK['type'].upper()} ({ACTIVE_TASK['req_id']})"

    pending_cnt = len(DB["pending_requests"])
    text = (
        f"⚡ <b>{BRAND_NAME} {BRAND_VERSION} — Status & Queue</b>\n\n"
        f"⏱ Uptime: <b>{format_duration(uptime)}</b>\n"
        f"🔄 {restart_info}\n"
        f"⚡ Active Task: <b>{escape_html(active_str)}</b>\n"
        f"📥 Queued Tasks: <b>{len(QUEUED_TASKS)}</b>\n"
        f"⏳ Pending User Approvals: <b>{pending_cnt}</b>\n\n"
        f"👥 Accounts: <b>{len(DB['accounts'])}</b>\n"
        f"⚙️ Saved Formats: <b>{len(DB['formats'])}</b>\n"
        f"🧹 Tracked Channels: <b>{total_tracked_channels()}</b>\n"
        f"🎯 Total Refers Done: <b>{DB['meta'].get('total_refers_done', 0)}</b>\n\n{BRAND_CREDIT_HTML}"
    )
    kb_rows = []
    if ACTIVE_TASK:
        kb_rows.append(
            [InlineKeyboardButton("🛑 Stop Active Task", callback_data=f"stop_task:{ACTIVE_TASK['req_id']}")]
        )
    if pending_cnt > 0:
        kb_rows.append([InlineKeyboardButton(f"📋 View Pending ({pending_cnt})", callback_data="view_pending")])
    kb_rows.append([InlineKeyboardButton("💾 Force Backup DB", callback_data="force_backup")])

    await bot.send_message(
        chat_id,
        text,
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(kb_rows) if kb_rows else None,
        disable_web_page_preview=True,
    )


async def show_settings_panel(bot, chat_id: int, message_id: Optional[int] = None):
    s = DB["settings"]
    dup_label = "ON ✅" if s.get("skip_duplicates", True) else "OFF ❌"
    cap_label = "ON ✅" if s.get("captcha_relay", True) else "OFF ❌"
    text = (
        f"⚡ <b>{BRAND_NAME}</b> • 🔧 <b>Settings</b>\n\n"
        f"⏱ Account Delay: <b>{s['delay_min']}s – {s['delay_max']}s</b>\n"
        f"🕒 User Submit Cooldown: <b>{s['user_cooldown']}s</b>\n"
        f"🔁 Skip Duplicate Bot/Account: <b>{dup_label}</b>\n"
        f"🖼 Captcha Admin Relay: <b>{cap_label}</b>\n"
        f"🚫 Banned Users: <b>{len(DB['banned_users'])}</b>"
    )
    rows = [
        [
            InlineKeyboardButton("⏱ Set Delay", callback_data="set_delay"),
            InlineKeyboardButton("🕒 Set Cooldown", callback_data="set_cooldown"),
        ],
        [
            InlineKeyboardButton(f"🔁 Duplicate Skip: {dup_label}", callback_data="toggle_dup"),
            InlineKeyboardButton(f"🖼 Captcha Relay: {cap_label}", callback_data="toggle_captcha"),
        ],
        [
            InlineKeyboardButton("🚫 Banned Users", callback_data="manage_bans"),
            InlineKeyboardButton("💾 Backup DB Now", callback_data="force_backup"),
        ],
    ]
    if GH_PAT and GITHUB_REPOSITORY:
        rows.append([InlineKeyboardButton("🔄 Trigger Next 6h Run Now", callback_data="manual_handoff")])

    kb = InlineKeyboardMarkup(rows)
    if message_id:
        await safe_edit_text(bot, chat_id, message_id, text, kb)
    else:
        await bot.send_message(chat_id, text, parse_mode=ParseMode.HTML, reply_markup=kb)


def build_approval_keyboard(req_id: str, acc_count: int, is_user_req: bool) -> InlineKeyboardMarkup:
    counts = []
    if acc_count > 0:
        counts.append(InlineKeyboardButton(f"✅ All ({acc_count})", callback_data=f"appr:{req_id}:{acc_count}"))
        for c in (5, 3, 1):
            if c < acc_count:
                counts.append(InlineKeyboardButton(f"✅ {c} Acc", callback_data=f"appr:{req_id}:{c}"))
    else:
        counts.append(InlineKeyboardButton("⚠️ No Accounts", callback_data="noop"))

    rows = [counts]
    if is_user_req:
        rows.append(
            [
                InlineKeyboardButton("📝 +Manual Channels", callback_data=f"addch:{req_id}"),
                InlineKeyboardButton("❌ Reject", callback_data=f"rej:{req_id}"),
            ]
        )
        rows.append([InlineKeyboardButton("🚫 Reject & Ban User", callback_data=f"rejban:{req_id}")])
    else:
        rows.append(
            [
                InlineKeyboardButton("📝 +Manual Channels", callback_data=f"addch:{req_id}"),
                InlineKeyboardButton("❌ Cancel", callback_data=f"rej:{req_id}"),
            ]
        )
    return InlineKeyboardMarkup(rows)


# =============================================================================
# COMMAND & MESSAGE HANDLERS
# =============================================================================

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user:
        return

    if is_admin(user.id):
        old_state = ADMIN_STATES.pop(user.id, None)
        if old_state and old_state.get("client"):
            try:
                await old_state["client"].disconnect()
            except Exception:
                pass
        await update.message.reply_text(
            f"⚡ <b>{BRAND_NAME} {BRAND_VERSION} — Admin Panel</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"👋 Welcome back, <b>{escape_html(user.first_name)}</b>!\n\n"
            f"• Seedha koi bhi referral link (<code>https://t.me/Bot?start=code</code>) bhejo refer chalane ke liye.\n"
            f"• Neeche ke buttons se Accounts, Custom Formats aur Channel Cleanup manage karo.\n\n"
            f"👥 Accounts: <b>{len(DB['accounts'])}</b> | ⚙️ Formats: <b>{len(DB['formats'])}</b> | "
            f"🧹 Tracked: <b>{total_tracked_channels()}</b>\n\n"
            f"{BRAND_CREDIT_HTML}",
            parse_mode=ParseMode.HTML,
            reply_markup=admin_reply_keyboard(),
            disable_web_page_preview=True,
        )
        return

    if user.id in DB["banned_users"]:
        await update.message.reply_text(
            f"🚫 Tumhe <b>{BRAND_NAME}</b> ka access nahi hai.",
            parse_mode=ParseMode.HTML,
        )
        return

    await update.message.reply_text(
        f"⚡ <b>Welcome to {BRAND_NAME}!</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"Apna Telegram bot referral link bhejo (format: <code>https://t.me/BotName?start=code</code>).\n"
        f"Admin approve karte hi tumhara refer process ho jayega aur tumhe notification mil jayega!\n\n"
        f"ℹ️ Developer info ke liye /about bhejo.\n"
        f"{BRAND_CREDIT_HTML}",
        parse_mode=ParseMode.HTML,
        disable_web_page_preview=True,
    )


async def cmd_about(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    await update.message.reply_text(
        f"⚡ <b>{BRAND_NAME}</b> (<code>{BRAND_VERSION}</code>)\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"👨‍💻 <b>Developer:</b> {DEVELOPER_NAME}\n"
        f"📸 <b>Instagram:</b> <a href=\"{DEVELOPER_URL}\">{DEVELOPER_HANDLE}</a>\n\n"
        f"<b>Features:</b>\n"
        f"• Multi-Account Telegram Referral Engine\n"
        f"• Smart Force-Join (Channels + Folders) & Custom JSON Recipes\n"
        f"• Auto Terms Agree, Math Solver & Image Captcha Relay\n"
        f"• Admin Approval Queue & FloodWait Auto-Skip\n"
        f"• Selective Bot-Joined Channel Cleanup\n"
        f"• 24/7 Cloud Storage & Auto-Handoff\n\n"
        f"© {datetime.now(IST).year} {DEVELOPER_NAME}. All rights reserved.",
        parse_mode=ParseMode.HTML,
        disable_web_page_preview=True,
    )


async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if user and is_admin(user.id):
        state = ADMIN_STATES.pop(user.id, None)
        if state and state.get("client"):
            try:
                await state["client"].disconnect()
            except Exception:
                pass
        await update.message.reply_text("❌ Current action cancel kar diya.", reply_markup=admin_reply_keyboard())


def build_otp_numpad() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("1", callback_data="otp_key:1"),
                InlineKeyboardButton("2", callback_data="otp_key:2"),
                InlineKeyboardButton("3", callback_data="otp_key:3"),
            ],
            [
                InlineKeyboardButton("4", callback_data="otp_key:4"),
                InlineKeyboardButton("5", callback_data="otp_key:5"),
                InlineKeyboardButton("6", callback_data="otp_key:6"),
            ],
            [
                InlineKeyboardButton("7", callback_data="otp_key:7"),
                InlineKeyboardButton("8", callback_data="otp_key:8"),
                InlineKeyboardButton("9", callback_data="otp_key:9"),
            ],
            [
                InlineKeyboardButton("⌫", callback_data="otp_key:back"),
                InlineKeyboardButton("0", callback_data="otp_key:0"),
                InlineKeyboardButton("✅ Submit", callback_data="otp_key:submit"),
            ],
            [
                InlineKeyboardButton("🔄 Clear", callback_data="otp_key:clear"),
                InlineKeyboardButton("❌ Cancel", callback_data="otp_key:cancel"),
            ],
        ]
    )


def build_otp_prompt_text(phone: str, otp_buf: str = "", error_note: str = "") -> str:
    spaced = " ".join(otp_buf) if otp_buf else "— — — — —"
    err_line = f"\n\n⚠️ {escape_html(error_note)}" if error_note else ""
    return (
        f"📩 OTP <code>{escape_html(phone)}</code> par bhej diya gaya hai!\n\n"
        f"🔢 <b>OTP:</b> <code>{spaced}</code>\n\n"
        f"👇 Neeche <b>keypad buttons</b> se digits tap karke <b>✅ Submit</b> dabao "
        f"(spaces ki tension khatam, OTP expire nahi hoga!).\n"
        f"<i>Ya text me bhi bhej sakte ho (agar SMS/dusre phone pe aaya ho).</i>"
        f"{err_line}"
    )


async def complete_otp_signin(
    bot,
    chat_id: int,
    user_id: int,
    otp: str,
    prompt_msg_id: Optional[int] = None,
) -> None:
    state = ADMIN_STATES.get(user_id)
    if not state or state.get("step") != "acc_otp":
        return

    client: TelegramClient = state["client"]
    phone = state["phone"]
    msg_id = prompt_msg_id or state.get("otp_msg_id")

    async def reply_or_edit(text: str, markup=None):
        if msg_id:
            await safe_edit_text(bot, chat_id, msg_id, text, markup)
        else:
            await bot.send_message(chat_id, text, parse_mode=ParseMode.HTML, reply_markup=markup)

    try:
        await client.sign_in(phone=phone, code=otp, phone_code_hash=state["phone_code_hash"])
        me = await client.get_me()
        session_str = client.session.save()
        await client.disconnect()
        ADMIN_STATES.pop(user_id, None)

        DB["accounts"].append(
            {
                "phone": phone,
                "session": session_str,
                "user_id": me.id,
                "name": f"{me.first_name or ''} {me.last_name or ''}".strip() or phone,
                "username": me.username,
                "added_at": now_ist(),
                "status": "Active",
            }
        )
        await save_db(bot)
        await reply_or_edit(
            f"✅ <b>Account successfully add & backup ho gaya!</b>\n"
            f"👤 Name: <b>{escape_html(me.first_name)}</b>\n"
            f"📱 Phone: <code>{escape_html(phone)}</code>\n"
            f"👥 Total Accounts: <b>{len(DB['accounts'])}</b>",
            markup=None,
        )
    except SessionPasswordNeededError:
        state["step"] = "acc_2fa"
        state["otp_buf"] = ""
        state["submitting"] = False
        await reply_or_edit(
            f"🔐 Account <code>{escape_html(phone)}</code> par 2FA enabled hai.\n"
            f"Ab 2FA password type karke bhejo (/cancel to cancel):",
            markup=None,
        )
    except (PhoneCodeInvalidError, PhoneCodeExpiredError):
        state["otp_buf"] = ""
        state["submitting"] = False
        await reply_or_edit(
            build_otp_prompt_text(
                phone,
                "",
                "Galat ya expired OTP! Dobara keypad se enter karo (ya Cancel karke naya OTP bhejo).",
            ),
            markup=build_otp_numpad(),
        )
    except Exception as e:
        try:
            await client.disconnect()
        except Exception:
            pass
        ADMIN_STATES.pop(user_id, None)
        await reply_or_edit(f"❌ Login error: <code>{escape_html(e)}</code>", markup=None)


async def handle_admin_wizard(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Returns True if message was consumed by an active admin wizard state."""
    user_id = update.effective_user.id
    state = ADMIN_STATES.get(user_id)
    if not state:
        return False

    text = (update.message.text or "").strip()
    step = state["step"]

    # 1. ADD ACCOUNT WIZARD
    if step == "acc_phone":
        phone = re.sub(r"\s+", "", text)
        if not phone.startswith("+") or not phone[1:].isdigit() or len(phone) < 8:
            await update.message.reply_text("❌ Sahi format me phone number bhejo, jaise: <code>+919876543210</code>\n(/cancel se band karo)", parse_mode=ParseMode.HTML)
            return True

        if get_account_by_phone(phone):
            ADMIN_STATES.pop(user_id, None)
            await update.message.reply_text("⚠️ Ye phone number pehle se added hai!")
            return True

        wait_msg = await update.message.reply_text("⏳ Telegram OTP bhej raha hoon...")
        client = TelegramClient(StringSession(), API_ID, API_HASH)
        try:
            await client.connect()
            sent = await client.send_code_request(phone)
            state["step"] = "acc_otp"
            state["phone"] = phone
            state["phone_code_hash"] = sent.phone_code_hash
            state["client"] = client
            state["otp_buf"] = ""
            state["otp_msg_id"] = wait_msg.message_id
            state["submitting"] = False
            await wait_msg.edit_text(
                build_otp_prompt_text(phone, ""),
                parse_mode=ParseMode.HTML,
                reply_markup=build_otp_numpad(),
            )
        except Exception as e:
            await client.disconnect()
            ADMIN_STATES.pop(user_id, None)
            await wait_msg.edit_text(f"❌ OTP bhejne me error: {e}")
        return True

    if step == "acc_otp":
        otp = re.sub(r"\D+", "", text)
        if not otp:
            await update.message.reply_text(
                "❌ Upar diye gaye <b>keypad buttons</b> se OTP enter karo (ya spaces ke saath digits bhejo).",
                parse_mode=ParseMode.HTML,
            )
            return True
        if state.get("submitting"):
            return True
        state["submitting"] = True
        await complete_otp_signin(context.bot, update.effective_chat.id, user_id, otp)
        return True

    if step == "acc_2fa":
        client: TelegramClient = state["client"]
        phone = state["phone"]
        try:
            await client.sign_in(password=text)
            me = await client.get_me()
            session_str = client.session.save()
            await client.disconnect()
            ADMIN_STATES.pop(user_id, None)

            DB["accounts"].append(
                {
                    "phone": phone,
                    "session": session_str,
                    "user_id": me.id,
                    "name": f"{me.first_name or ''} {me.last_name or ''}".strip() or phone,
                    "username": me.username,
                    "added_at": now_ist(),
                    "status": "Active",
                }
            )
            await save_db(context.bot)
            await update.message.reply_text(
                f"✅ 2FA Account add & backup ho gaya: <b>{escape_html(me.first_name)}</b> (<code>{escape_html(phone)}</code>)",
                parse_mode=ParseMode.HTML,
            )
        except Exception as e:
            await update.message.reply_text(f"❌ 2FA password error: {e}\nDobara try karo ya /cancel bhejo.")
        return True

    # 2. ADD / UPDATE BOT FORMAT (JSON RECIPE)
    if step == "fmt_add":
        cleaned = text.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```[a-zA-Z]*\n?", "", cleaned)
            cleaned = re.sub(r"\n?```$", "", cleaned).strip()
        try:
            data = json.loads(cleaned)
            if not isinstance(data, dict) or not data.get("bot"):
                raise ValueError("'bot' key missing hai (jaise \"bot\": \"MyBotName\").")
            bname = str(data["bot"]).strip().lstrip("@").lower()
            data["bot"] = bname
            data.setdefault("note", "Custom Format")
            data.setdefault("channels", [])
            data.setdefault("steps", [])
            DB["formats"][bname] = data
            ADMIN_STATES.pop(user_id, None)
            await save_db(context.bot)
            await update.message.reply_text(
                f"✅ Format save & backup ho gaya!\n"
                f"🤖 Bot: <b>@{escape_html(bname)}</b>\n"
                f"📝 Note: {escape_html(data['note'])}\n"
                f"📢 Channels: {len(data['channels'])} | 🔧 Steps: {len(data['steps'])}",
                parse_mode=ParseMode.HTML,
            )
        except Exception as e:
            await update.message.reply_text(
                f"❌ JSON error: <code>{escape_html(e)}</code>\nSahi JSON paste karo ya /cancel karo.",
                parse_mode=ParseMode.HTML,
            )
        return True

    # 3. MANUAL CHANNELS FOR A SPECIFIC REQUEST
    if step == "manual_channels":
        req_id = state["req_id"]
        req = DB["pending_requests"].get(req_id) or PENDING_ADMIN_RUNS.get(req_id)
        ADMIN_STATES.pop(user_id, None)
        if not req:
            await update.message.reply_text("⚠️ Request expire ya already process ho chuka hai.")
            return True

        channels = [c.strip() for c in re.split(r"[\n,]+", text) if c.strip()]
        req["manual_channels"] = channels
        if req_id in DB["pending_requests"]:
            await save_db(context.bot)

        kb = build_approval_keyboard(req_id, len(DB["accounts"]), is_user_req=req.get("is_user_req", False))
        await update.message.reply_text(
            f"✅ <b>{len(channels)}</b> manual channels attach ho gaye (<code>{req_id}</code>)!\n"
            f"🤖 Bot: @{escape_html(req['bot_username'])}\n"
            f"Ab approve karke run kar do:",
            parse_mode=ParseMode.HTML,
            reply_markup=kb,
        )
        return True

    # 4. SETTINGS: DELAY
    if step == "set_delay":
        parts = re.findall(r"\d+", text)
        if len(parts) < 2:
            await update.message.reply_text("❌ Do numbers bhejo, jaise: <code>15 30</code>", parse_mode=ParseMode.HTML)
            return True
        d1, d2 = max(3, int(parts[0])), max(3, int(parts[1]))
        DB["settings"]["delay_min"] = min(d1, d2)
        DB["settings"]["delay_max"] = max(d1, d2)
        ADMIN_STATES.pop(user_id, None)
        await save_db(context.bot)
        await update.message.reply_text(f"✅ Delay update ho gaya: <b>{min(d1, d2)}s – {max(d1, d2)}s</b>", parse_mode=ParseMode.HTML)
        return True

    # 5. SETTINGS: COOLDOWN
    if step == "set_cooldown":
        parts = re.findall(r"\d+", text)
        if not parts:
            await update.message.reply_text("❌ Seconds me number bhejo, jaise: <code>120</code>", parse_mode=ParseMode.HTML)
            return True
        DB["settings"]["user_cooldown"] = int(parts[0])
        ADMIN_STATES.pop(user_id, None)
        await save_db(context.bot)
        await update.message.reply_text(f"✅ User cooldown set ho gaya: <b>{parts[0]}s</b>", parse_mode=ParseMode.HTML)
        return True

    return False


async def handle_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.effective_user:
        return

    user = update.effective_user
    text = (update.message.text or "").strip()
    if not text:
        return

    # Admin handling
    if is_admin(user.id):
        # Bottom keyboard shortcuts always cancel any stuck wizard
        menu_buttons = {
            "🚀 New Refer",
            "👥 Accounts",
            "🧹 Leave Channels",
            "⚙️ Bot Formats",
            "📊 Queue & Status",
            "🔧 Settings",
        }
        if text in menu_buttons:
            st = ADMIN_STATES.pop(user.id, None)
            if st and st.get("client"):
                try:
                    await st["client"].disconnect()
                except Exception:
                    pass
            if text == "🚀 New Refer":
                await update.message.reply_text(
                    "🔗 Referral link bhejo (format: <code>https://t.me/BotName?start=code</code>)",
                    parse_mode=ParseMode.HTML,
                )
            elif text == "👥 Accounts":
                await show_accounts_panel(context.bot, update.effective_chat.id)
            elif text == "🧹 Leave Channels":
                await show_leave_panel(context.bot, update.effective_chat.id)
            elif text == "⚙️ Bot Formats":
                await show_formats_panel(context.bot, update.effective_chat.id)
            elif text == "📊 Queue & Status":
                await show_status_panel(context.bot, update.effective_chat.id)
            elif text == "🔧 Settings":
                await show_settings_panel(context.bot, update.effective_chat.id)
            return

        # Check active admin wizard
        if await handle_admin_wizard(update, context):
            return

        # If a Captcha Relay is waiting for admin text answer, deliver it immediately
        if (
            ACTIVE_CAPTCHA_RELAY
            and not ACTIVE_CAPTCHA_RELAY["event"].is_set()
            and ACTIVE_CAPTCHA_RELAY.get("admin_chat_id") == update.effective_chat.id
        ):
            ACTIVE_CAPTCHA_RELAY["answer_type"] = "text"
            ACTIVE_CAPTCHA_RELAY["answer_val"] = text
            ACTIVE_CAPTCHA_RELAY["event"].set()
            await update.message.reply_text(
                f"✅ Captcha answer <code>{escape_html(text)}</code> bhej diya! Task continue ho raha hai...",
                parse_mode=ParseMode.HTML,
            )
            return

        # Direct link submission by Admin
        bot_username, ref_code, err = parse_referral_link(text)
        if err:
            await update.message.reply_text(f"⚠️ {escape_html(err)}", parse_mode=ParseMode.HTML)
            return

        req_id = f"ADM-{uuid.uuid4().hex[:5].upper()}"
        bot_key = bot_username.lower()
        has_fmt = bot_key in DB["formats"]
        prev_cnt = len(DB["refer_history"].get(bot_key, []))

        PENDING_ADMIN_RUNS[req_id] = {
            "req_id": req_id,
            "bot_username": bot_username,
            "ref_code": ref_code,
            "requester_id": user.id,
            "requester_name": user.first_name,
            "manual_channels": [],
            "is_user_req": False,
        }
        kb = build_approval_keyboard(req_id, len(DB["accounts"]), is_user_req=False)
        await update.message.reply_text(
            f"🚀 <b>Ready to Refer</b> (<code>{req_id}</code>)\n"
            f"🤖 Bot: <b>@{escape_html(bot_username)}</b>\n"
            f"🔑 Ref Code: <code>{escape_html(ref_code)}</code>\n"
            f"📋 Mode: <b>{'Saved Format ✅' if has_fmt else 'Smart Auto-Detect 🤖'}</b>\n"
            f"🔁 Previously referred accounts: <b>{prev_cnt}/{len(DB['accounts'])}</b>\n\n"
            f"Kitne accounts se chalana hai?",
            parse_mode=ParseMode.HTML,
            reply_markup=kb,
        )
        return

    # --- NORMAL USER SUBMISSION ---
    if user.id in DB["banned_users"]:
        await update.message.reply_text(f"🚫 Tumhe <b>{BRAND_NAME}</b> se ban kar diya gaya hai.", parse_mode=ParseMode.HTML)
        return

    cooldown = DB["settings"].get("user_cooldown", 120)
    last_ts = USER_LAST_SUBMIT.get(user.id, 0)
    if time.time() - last_ts < cooldown:
        rem = int(cooldown - (time.time() - last_ts))
        await update.message.reply_text(f"⏳ Thoda ruko! Agla link <b>{rem}s</b> baad bhej sakte ho.", parse_mode=ParseMode.HTML)
        return

    bot_username, ref_code, err = parse_referral_link(text)
    if err:
        await update.message.reply_text(f"❌ {escape_html(err)}", parse_mode=ParseMode.HTML)
        return

    USER_LAST_SUBMIT[user.id] = time.time()
    req_id = f"REQ-{uuid.uuid4().hex[:5].upper()}"
    bot_key = bot_username.lower()
    has_fmt = bot_key in DB["formats"]
    prev_cnt = len(DB["refer_history"].get(bot_key, []))

    req_obj = {
        "req_id": req_id,
        "bot_username": bot_username,
        "ref_code": ref_code,
        "requester_id": user.id,
        "requester_name": user.first_name or "User",
        "requester_username": user.username or "",
        "manual_channels": [],
        "is_user_req": True,
        "created_at": now_ist(),
    }
    DB["pending_requests"][req_id] = req_obj
    await save_db(context.bot)

    await update.message.reply_text(
        f"✅ Tumhara link admin approval ke liye bhej diya gaya hai!\n"
        f"🆔 Request ID: <code>{req_id}</code>\n"
        f"🤖 Bot: @{escape_html(bot_username)}\n\n"
        f"Admin approve karte hi tumhe update mil jayega.\n\n"
        f"{BRAND_CREDIT_HTML}",
        parse_mode=ParseMode.HTML,
        disable_web_page_preview=True,
    )

    uname_str = f"@{user.username}" if user.username else "No username"
    kb = build_approval_keyboard(req_id, len(DB["accounts"]), is_user_req=True)
    admin_msg = (
        f"⚡ <b>{BRAND_NAME}</b> • 📩 <b>New Approval Request</b> (<code>{req_id}</code>)\n\n"
        f"👤 User: <b>{escape_html(user.first_name)}</b> ({escape_html(uname_str)} | <code>{user.id}</code>)\n"
        f"🤖 Bot: <b>@{escape_html(bot_username)}</b>\n"
        f"🔑 Ref: <code>{escape_html(ref_code)}</code>\n"
        f"🔗 Link: https://t.me/{escape_html(bot_username)}?start={escape_html(ref_code)}\n"
        f"📋 Mode: <b>{'Saved Format ✅' if has_fmt else 'Smart Auto-Detect 🤖'}</b>\n"
        f"🔁 Already referred: <b>{prev_cnt}/{len(DB['accounts'])}</b>"
    )
    for aid in ADMIN_IDS:
        try:
            await context.bot.send_message(
                chat_id=aid,
                text=admin_msg,
                parse_mode=ParseMode.HTML,
                reply_markup=kb,
                disable_web_page_preview=True,
            )
        except Exception as e:
            logger.error("Failed to notify admin %s: %s", aid, e)


# =============================================================================
# CALLBACK QUERY HANDLERS (ALL INLINE BUTTONS)
# =============================================================================

async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global HANDOFF_IN_PROGRESS
    query = update.callback_query
    if not query or not update.effective_user:
        return

    user_id = update.effective_user.id
    if not is_admin(user_id):
        await query.answer("Sirf admin use kar sakta hai.", show_alert=True)
        return

    data = query.data or ""
    chat_id = query.message.chat_id
    msg_id = query.message.message_id

    if data == "noop":
        await query.answer("Pehle Accounts add karo!", show_alert=True)
        return

    # --- CAPTCHA ADMIN RELAY CALLBACKS ---
    if data.startswith("cap_btn:"):
        parts = data.split(":")
        if len(parts) == 4:
            _, token, r_str, c_str = parts
            if (
                ACTIVE_CAPTCHA_RELAY
                and ACTIVE_CAPTCHA_RELAY.get("token") == token
                and not ACTIVE_CAPTCHA_RELAY["event"].is_set()
            ):
                ACTIVE_CAPTCHA_RELAY["answer_type"] = "btn"
                ACTIVE_CAPTCHA_RELAY["answer_val"] = (int(r_str), int(c_str))
                ACTIVE_CAPTCHA_RELAY["event"].set()
                await query.answer("✅ Button answer sent!")
            else:
                await query.answer("Ye captcha expire ya already solve ho chuka hai.", show_alert=True)
        return

    if data.startswith("cap_skip:"):
        token = data.split(":", 1)[1]
        if (
            ACTIVE_CAPTCHA_RELAY
            and ACTIVE_CAPTCHA_RELAY.get("token") == token
            and not ACTIVE_CAPTCHA_RELAY["event"].is_set()
        ):
            ACTIVE_CAPTCHA_RELAY["answer_type"] = "skip"
            ACTIVE_CAPTCHA_RELAY["event"].set()
            await query.answer("⏭ Captcha skipped!")
        else:
            await query.answer("Ye captcha already finish ho chuka hai.", show_alert=True)
        return

    # --- STOP ACTIVE TASK ---
    if data.startswith("stop_task:"):
        req_id = data.split(":", 1)[1]
        if ACTIVE_TASK and ACTIVE_TASK.get("req_id") == req_id and ACTIVE_CANCEL_EVENT:
            ACTIVE_CANCEL_EVENT.set()
            if ACTIVE_CAPTCHA_RELAY and not ACTIVE_CAPTCHA_RELAY["event"].is_set():
                ACTIVE_CAPTCHA_RELAY["answer_type"] = "skip"
                ACTIVE_CAPTCHA_RELAY["event"].set()
            await query.answer("🛑 Task roka ja raha hai...", show_alert=False)
        else:
            await query.answer("Ye task already finish ho chuka hai.", show_alert=True)
        return

    # --- APPROVE / RUN REQUEST ---
    if data.startswith("appr:"):
        if HANDOFF_IN_PROGRESS:
            await query.answer("🔄 Bot 6h restart kar raha hai, 15 sec baad click karo!", show_alert=True)
            return

        _, req_id, count_str = data.split(":")
        count = int(count_str)
        req = DB["pending_requests"].pop(req_id, None) or PENDING_ADMIN_RUNS.pop(req_id, None)
        if not req:
            await query.answer("Ye request already process/cancel ho chuka hai.", show_alert=True)
            return

        await save_db(context.bot)
        pos = enqueue_task(
            {
                "type": "refer",
                "req_id": req_id,
                "bot_username": req["bot_username"],
                "ref_code": req["ref_code"],
                "count": count,
                "manual_channels": req.get("manual_channels", []),
                "requester_id": req.get("requester_id"),
                "admin_chat_id": chat_id,
            }
        )
        await query.answer(f"✅ Approved! Queue position: #{pos}")
        await safe_edit_text(
            context.bot,
            chat_id,
            msg_id,
            text=(
                f"✅ <b>Approved & Queued</b> (<code>{req_id}</code>)\n"
                f"🤖 Bot: @{escape_html(req['bot_username'])}\n"
                f"👥 Accounts: <b>{count}</b> | Queue Pos: <b>#{pos}</b>"
            ),
            reply_markup=None,
        )
        if req.get("is_user_req") and req.get("requester_id"):
            try:
                await context.bot.send_message(
                    chat_id=req["requester_id"],
                    text=(
                        f"🎉 Tumhara request <code>{req_id}</code> approve ho gaya!\n"
                        f"🤖 Bot: @{escape_html(req['bot_username'])}\n"
                        f"⏳ Queue me add kar diya gaya hai, complete hote hi message aa jayega.\n\n{BRAND_CREDIT_HTML}"
                    ),
                    parse_mode=ParseMode.HTML,
                    disable_web_page_preview=True,
                )
            except Exception:
                pass
        return

    # --- ADD MANUAL CHANNELS BEFORE APPROVING ---
    if data.startswith("addch:"):
        req_id = data.split(":", 1)[1]
        if req_id not in DB["pending_requests"] and req_id not in PENDING_ADMIN_RUNS:
            await query.answer("Request nahi mila.", show_alert=True)
            return
        ADMIN_STATES[user_id] = {"step": "manual_channels", "req_id": req_id}
        await query.answer()
        await context.bot.send_message(
            chat_id,
            f"📝 Request <code>{req_id}</code> ke liye force-join channels bhejo (comma ya new line se separate karo).\n"
            f"Example:\n<code>@channel1\nhttps://t.me/+InviteHash</code>\n(/cancel to cancel)",
            parse_mode=ParseMode.HTML,
        )
        return

    # --- REJECT / REJECT & BAN ---
    if data.startswith("rej:") or data.startswith("rejban:"):
        is_ban = data.startswith("rejban:")
        req_id = data.split(":", 1)[1]
        req = DB["pending_requests"].pop(req_id, None) or PENDING_ADMIN_RUNS.pop(req_id, None)
        if not req:
            await query.answer("Request already processed.", show_alert=True)
            return

        uid = req.get("requester_id")
        if is_ban and uid and not is_admin(uid) and uid not in DB["banned_users"]:
            DB["banned_users"].append(uid)

        await save_db(context.bot)
        await query.answer("🚫 Rejected & Banned" if is_ban else "❌ Rejected")
        await safe_edit_text(
            context.bot,
            chat_id,
            msg_id,
            text=f"{'🚫 <b>Rejected & User Banned</b>' if is_ban else '❌ <b>Rejected / Cancelled</b>'} (<code>{req_id}</code>)",
            reply_markup=None,
        )
        if req.get("is_user_req") and uid:
            try:
                await context.bot.send_message(
                    chat_id=uid,
                    text=f"❌ Tumhara request <code>{req_id}</code> admin ne reject kar diya.\n\n{BRAND_CREDIT_HTML}",
                    disable_web_page_preview=True,
                    parse_mode=ParseMode.HTML,
                )
            except Exception:
                pass
        return

    # --- OTP KEYPAD CALLBACKS ---
    if data.startswith("otp_key:"):
        state = ADMIN_STATES.get(user_id)
        if not state or state.get("step") != "acc_otp":
            await query.answer("OTP session active nahi hai.", show_alert=True)
            return

        key = data.split(":", 1)[1]
        phone = state["phone"]
        buf = state.get("otp_buf", "")

        if key.isdigit():
            if len(buf) >= 8:
                await query.answer("Max 8 digits allowed.", show_alert=False)
                return
            buf += key
            state["otp_buf"] = buf
            await query.answer()
            await safe_edit_text(
                context.bot,
                chat_id,
                msg_id,
                build_otp_prompt_text(phone, buf),
                build_otp_numpad(),
            )
            return

        if key == "back":
            if buf:
                buf = buf[:-1]
                state["otp_buf"] = buf
                await safe_edit_text(
                    context.bot,
                    chat_id,
                    msg_id,
                    build_otp_prompt_text(phone, buf),
                    build_otp_numpad(),
                )
            await query.answer()
            return

        if key == "clear":
            state["otp_buf"] = ""
            await query.answer("Cleared")
            await safe_edit_text(
                context.bot,
                chat_id,
                msg_id,
                build_otp_prompt_text(phone, ""),
                build_otp_numpad(),
            )
            return

        if key == "cancel":
            st = ADMIN_STATES.pop(user_id, None)
            if st and st.get("client"):
                try:
                    await st["client"].disconnect()
                except Exception:
                    pass
            await query.answer("Cancelled")
            await safe_edit_text(context.bot, chat_id, msg_id, "❌ Account login cancel kar diya.", None)
            return

        if key == "submit":
            if len(buf) < 4:
                await query.answer("Pehle poora OTP enter karo!", show_alert=True)
                return
            if state.get("submitting"):
                await query.answer("Verifying...", show_alert=False)
                return
            state["submitting"] = True
            await query.answer("⏳ Verifying OTP...")
            await safe_edit_text(
                context.bot,
                chat_id,
                msg_id,
                f"⏳ <code>{escape_html(phone)}</code> ka OTP verify ho raha hai...",
                None,
            )
            await complete_otp_signin(context.bot, chat_id, user_id, buf, prompt_msg_id=msg_id)
            return

    # --- ACCOUNTS CALLBACKS ---
    if data == "acc_add":
        ADMIN_STATES[user_id] = {"step": "acc_phone"}
        await query.answer()
        await context.bot.send_message(
            chat_id,
            "📱 Naye account ka phone number bhejo country code ke saath:\n"
            "Example: <code>+919876543210</code>\n\n(/cancel to cancel)",
            parse_mode=ParseMode.HTML,
        )
        return

    if data == "acc_health":
        await query.answer("🩺 Checking accounts...")
        if not DB["accounts"]:
            await context.bot.send_message(chat_id, "❌ Koi account nahi hai.")
            return
        status_msg = await context.bot.send_message(chat_id, "🩺 Checking all accounts health...")
        report = []
        for acc in DB["accounts"]:
            client = TelegramClient(StringSession(acc["session"]), API_ID, API_HASH)
            try:
                await client.connect()
                if await client.is_user_authorized():
                    me = await client.get_me()
                    acc["name"] = f"{me.first_name or ''} {me.last_name or ''}".strip() or acc["phone"]
                    acc["status"] = "Active"
                    report.append(f"🟢 {acc['name']} ({acc['phone']}) — Active")
                else:
                    acc["status"] = "Logged Out"
                    report.append(f"🔴 {acc.get('name', acc['phone'])} ({acc['phone']}) — Logged Out")
            except FloodWaitError as e:
                report.append(f"🟡 {acc.get('name', acc['phone'])} — FloodWait {e.seconds}s")
            except Exception as e:
                acc["status"] = "Error"
                report.append(f"🔴 {acc.get('name', acc['phone'])} — {type(e).__name__}")
            finally:
                try:
                    await client.disconnect()
                except Exception:
                    pass
            await asyncio.sleep(1)

        await save_db(context.bot)
        await safe_edit_text(
            context.bot,
            chat_id,
            status_msg.message_id,
            "🩺 <b>Account Health Report</b>\n\n" + "\n".join(escape_html(x) for x in report),
        )
        return

    if data == "acc_remove_menu":
        await query.answer()
        if not DB["accounts"]:
            return
        rows = [
            [
                InlineKeyboardButton(
                    f"🗑 {a.get('name', a['phone'])} ({a['phone']})",
                    callback_data=f"acc_del:{a['phone']}",
                )
            ]
            for a in DB["accounts"]
        ]
        rows.append([InlineKeyboardButton("⬅️ Back", callback_data="acc_back")])
        await safe_edit_text(
            context.bot, chat_id, msg_id, "🗑 Kis account ko remove karna hai?", InlineKeyboardMarkup(rows)
        )
        return

    if data.startswith("acc_del:"):
        phone = data.split(":", 1)[1]
        DB["accounts"] = [a for a in DB["accounts"] if a["phone"] != phone]
        DB["joined_channels"].pop(phone, None)
        await save_db(context.bot)
        await query.answer("✅ Account removed!")
        await show_accounts_panel(context.bot, chat_id, msg_id)
        return

    if data == "acc_back":
        await query.answer()
        await show_accounts_panel(context.bot, chat_id, msg_id)
        return

    # --- LEAVE CHANNELS CALLBACKS ---
    if data == "leave_all":
        if total_tracked_channels() == 0:
            await query.answer("Koi tracked channel nahi hai!", show_alert=True)
            return
        req_id = f"CLN-{uuid.uuid4().hex[:5].upper()}"
        pos = enqueue_task({"type": "leave", "req_id": req_id, "target_phone": None, "admin_chat_id": chat_id})
        await query.answer(f"🧹 Cleanup queued (#{pos})")
        return

    if data == "leave_by_acc":
        await query.answer()
        rows = []
        for a in DB["accounts"]:
            cnt = len(DB["joined_channels"].get(a["phone"], []))
            if cnt > 0:
                rows.append(
                    [
                        InlineKeyboardButton(
                            f"🧹 {a.get('name', a['phone'])} ({cnt} ch)",
                            callback_data=f"leave_one:{a['phone']}",
                        )
                    ]
                )
        if not rows:
            await query.answer("Sab accounts clean hain!", show_alert=True)
            return
        rows.append([InlineKeyboardButton("⬅️ Back", callback_data="leave_back")])
        await safe_edit_text(
            context.bot, chat_id, msg_id, "👤 Kis account ke channels leave karne hain?", InlineKeyboardMarkup(rows)
        )
        return

    if data.startswith("leave_one:"):
        phone = data.split(":", 1)[1]
        req_id = f"CLN-{uuid.uuid4().hex[:5].upper()}"
        pos = enqueue_task({"type": "leave", "req_id": req_id, "target_phone": phone, "admin_chat_id": chat_id})
        await query.answer(f"🧹 Account cleanup queued (#{pos})")
        return

    if data == "leave_clear_only":
        DB["joined_channels"] = {}
        await save_db(context.bot)
        await query.answer("🗑 Tracker list cleared!")
        await show_leave_panel(context.bot, chat_id, msg_id)
        return

    if data == "leave_back":
        await query.answer()
        await show_leave_panel(context.bot, chat_id, msg_id)
        return

    # --- BOT FORMATS CALLBACKS ---
    if data == "fmt_add":
        ADMIN_STATES[user_id] = {"step": "fmt_add"}
        await query.answer()
        sample = json.dumps(
            {
                "bot": "ExampleReferBot",
                "note": "Join 2 channels then click Joined",
                "auto_detect_channels": False,
                "channels": ["@channel1", "https://t.me/+InviteHash"],
                "steps": [
                    {"action": "wait", "seconds": 3},
                    {"action": "click_text", "text": "Joined"},
                    {"action": "wait", "seconds": 2},
                    {"action": "click_text", "text": "Verify"},
                ],
            },
            indent=2,
        )
        await context.bot.send_message(
            chat_id,
            f"⚙️ <b>Naya Bot Format JSON paste karo:</b>\n\n"
            f"Example format:\n<pre>{escape_html(sample)}</pre>\n\n"
            f"Supported actions: <code>wait</code>, <code>join_channels</code>, <code>auto_join</code>, "
            f"<code>click_text</code>, <code>click_any</code>, <code>click_pos</code>, <code>send_text</code>, <code>send_start</code>, <code>agree_terms</code>, <code>solve_math</code>, <code>relay_captcha</code>\n\n"
            f"(/cancel to cancel)",
            parse_mode=ParseMode.HTML,
        )
        return

    if data == "fmt_guide":
        await query.answer()
        guide = (
            f"📖 <b>{BRAND_NAME} — JSON Recipe Guide</b>\n\n"
            "<b>Top-level keys:</b>\n"
            "• <code>bot</code>: Target bot username (bina @)\n"
            "• <code>note</code>: Short description\n"
            '• <code>start_mode</code>: <code>"message"</code> (default) ya <code>"deep_link"</code>\n'
            "• <code>start_wait</code>: Seconds wait after /start\n"
            "• <code>auto_detect_channels</code>: <code>true</code> / <code>false</code>\n"
            "• <code>channels</code>: List of <code>@ch</code>, <code>t.me/+hash</code>, <code>t.me/addlist/slug</code>\n\n"
            "<b>Step Actions:</b>\n"
            '• <code>{"action": "wait", "seconds": 3}</code>\n'
            '• <code>{"action": "auto_join"}</code> (channels + folders)\n'
            '• <code>{"action": "join_channels", "channels": [...]}</code>\n'
            '• <code>{"action": "agree_terms"}</code> (auto click I Agree / Accept)\n'
            '• <code>{"action": "solve_math"}</code>\n'
            '• <code>{"action": "relay_captcha", "timeout": 120}</code>\n'
            '• <code>{"action": "click_text", "text": "Joined"}</code>\n'
            '• <code>{"action": "click_any", "keywords": ["Joined", "Verify"]}</code>\n'
            '• <code>{"action": "click_pos", "row": 0, "col": 0}</code>\n'
            '• <code>{"action": "send_text", "text": "Done"}</code>\n'
            '• <code>{"action": "send_start"}</code>'
        )
        await context.bot.send_message(chat_id, guide, parse_mode=ParseMode.HTML)
        return

    if data.startswith("fmt_view:"):
        bname = data.split(":", 1)[1]
        rec = DB["formats"].get(bname)
        await query.answer()
        if not rec:
            return
        pretty = json.dumps(rec, indent=2, ensure_ascii=False)
        await context.bot.send_message(
            chat_id,
            f"⚙️ <b>Format for @{escape_html(bname)}</b>\n<pre>{escape_html(pretty)}</pre>",
            parse_mode=ParseMode.HTML,
        )
        return

    if data.startswith("fmt_del:"):
        bname = data.split(":", 1)[1]
        DB["formats"].pop(bname, None)
        await save_db(context.bot)
        await query.answer("🗑 Format deleted!")
        await show_formats_panel(context.bot, chat_id, msg_id)
        return

    # --- PENDING REQUESTS VIEW ---
    if data == "view_pending":
        await query.answer()
        if not DB["pending_requests"]:
            await context.bot.send_message(chat_id, "✨ Koi pending request nahi hai.")
            return
        for req_id, req in list(DB["pending_requests"].items())[:5]:
            kb = build_approval_keyboard(req_id, len(DB["accounts"]), is_user_req=True)
            await context.bot.send_message(
                chat_id,
                f"⏳ <b>Pending Request</b> (<code>{req_id}</code>)\n"
                f"👤 {escape_html(req.get('requester_name'))} (<code>{req.get('requester_id')}</code>)\n"
                f"🤖 @{escape_html(req['bot_username'])} | 🔑 <code>{escape_html(req['ref_code'])}</code>",
                parse_mode=ParseMode.HTML,
                reply_markup=kb,
            )
        return

    # --- SETTINGS CALLBACKS ---
    if data == "set_delay":
        ADMIN_STATES[user_id] = {"step": "set_delay"}
        await query.answer()
        await context.bot.send_message(
            chat_id,
            "⏱ Min aur Max delay seconds me bhejo (space se separate karke):\nExample: <code>15 30</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    if data == "set_cooldown":
        ADMIN_STATES[user_id] = {"step": "set_cooldown"}
        await query.answer()
        await context.bot.send_message(
            chat_id,
            "🕒 Normal users ke liye cooldown seconds me bhejo (0 = no cooldown):\nExample: <code>120</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    if data == "toggle_dup":
        DB["settings"]["skip_duplicates"] = not DB["settings"].get("skip_duplicates", True)
        await save_db(context.bot)
        await query.answer("✅ Setting updated!")
        await show_settings_panel(context.bot, chat_id, msg_id)
        return

    if data == "toggle_captcha":
        DB["settings"]["captcha_relay"] = not DB["settings"].get("captcha_relay", True)
        await save_db(context.bot)
        await query.answer("✅ Captcha Relay updated!")
        await show_settings_panel(context.bot, chat_id, msg_id)
        return

    if data == "manage_bans":
        await query.answer()
        if not DB["banned_users"]:
            await context.bot.send_message(chat_id, "✨ Koi banned user nahi hai.")
            return
        rows = [
            [InlineKeyboardButton(f"🔓 Unban {uid}", callback_data=f"unban:{uid}")]
            for uid in DB["banned_users"]
        ]
        rows.append([InlineKeyboardButton("⬅️ Back", callback_data="settings_back")])
        await safe_edit_text(
            context.bot, chat_id, msg_id, "🚫 <b>Banned Users</b> (Unban karne ke liye tap karo):", InlineKeyboardMarkup(rows)
        )
        return

    if data.startswith("unban:"):
        uid = int(data.split(":", 1)[1])
        if uid in DB["banned_users"]:
            DB["banned_users"].remove(uid)
            await save_db(context.bot)
        await query.answer("🔓 User unbanned!")
        await show_settings_panel(context.bot, chat_id, msg_id)
        return

    if data == "settings_back":
        await query.answer()
        await show_settings_panel(context.bot, chat_id, msg_id)
        return

    if data == "force_backup":
        ok = await save_db(context.bot)
        await query.answer("💾 Backup saved to storage channel!" if ok else "❌ Backup failed!", show_alert=True)
        return

    if data == "manual_handoff":
        await query.answer("🔄 Next GitHub Actions run trigger ho raha hai...", show_alert=True)
        HANDOFF_IN_PROGRESS = True
        SHUTDOWN_EVENT.set()
        return


# =============================================================================
# MAIN ASYNC ENTRYPOINT WITH ZERO-CONFLICT 6H HANDOFF
# =============================================================================

async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    err = context.error
    if isinstance(err, (NetworkError, TimedOut)):
        logger.warning("Transient Telegram network error: %s", err)
    else:
        logger.error("Unhandled update error: %s", err, exc_info=err)


async def main():
    if not BOT_TOKEN or not API_ID or not API_HASH or not ADMIN_IDS:
        raise RuntimeError(
            "Missing required env vars! Set BOT_TOKEN, API_ID, API_HASH, ADMIN_ID, STORAGE_CHANNEL_ID."
        )

    req = RetryingHTTPXRequest(
        connection_pool_size=32,
        connect_timeout=30.0,
        read_timeout=30.0,
        write_timeout=30.0,
        pool_timeout=30.0,
        http_version="1.1",
    )
    poll_req = RetryingHTTPXRequest(
        connection_pool_size=8,
        connect_timeout=30.0,
        read_timeout=45.0,
        write_timeout=30.0,
        pool_timeout=30.0,
        http_version="1.1",
    )

    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .request(req)
        .get_updates_request(poll_req)
        .build()
    )
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("admin", cmd_start))
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    app.add_handler(CommandHandler("about", cmd_about))
    app.add_handler(CallbackQueryHandler(handle_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message))
    app.add_error_handler(error_handler)

    # Signal handlers for graceful exit
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, SHUTDOWN_EVENT.set)
        except NotImplementedError:
            pass

    await app.initialize()
    await load_db(app.bot)
    await app.start()

    worker_task = asyncio.create_task(queue_worker(app))
    watchdog_task = asyncio.create_task(handoff_watchdog(app))

    await app.updater.start_polling(drop_pending_updates=False, allowed_updates=Update.ALL_TYPES)
    logger.info(
        "%s %s (by %s %s) is online! Accounts: %d | Formats: %d",
        BRAND_NAME,
        BRAND_VERSION,
        DEVELOPER_NAME,
        DEVELOPER_HANDLE,
        len(DB["accounts"]),
        len(DB["formats"]),
    )
    mode_tag = "GitHub Actions 24/7" if (GH_PAT and GITHUB_REPOSITORY) else "Local Mode"
    for aid in ADMIN_IDS:
        try:
            await app.bot.send_message(
                aid,
                f"🟢 <b>{BRAND_NAME} {BRAND_VERSION} Online</b>\n"
                f"• Mode: <b>{mode_tag}</b>\n"
                f"• Accounts: <b>{len(DB['accounts'])}</b> | Formats: <b>{len(DB['formats'])}</b> | "
                f"Tracked Joins: <b>{total_tracked_channels()}</b>\n"
                f"• Started: <i>{now_ist()}</i>",
                parse_mode=ParseMode.HTML,
                disable_notification=True,
            )
        except Exception:
            pass

    # Wait until shutdown or 6h handoff
    await SHUTDOWN_EVENT.wait()

    logger.info("Shutdown/Handoff initiated. Waiting for active task if any...")

    # Wait up to 6 minutes for current running refer task to finish cleanly
    wait_start = time.time()
    while ACTIVE_TASK is not None and (time.time() - wait_start) < 360:
        await asyncio.sleep(2)

    if ACTIVE_TASK is not None and ACTIVE_CANCEL_EVENT is not None:
        ACTIVE_CANCEL_EVENT.set()
        await asyncio.sleep(5)

    # Stop polling FIRST so next GitHub runner never gets 409 Conflict
    try:
        await app.updater.stop()
    except Exception as e:
        logger.warning("Updater stop warning: %s", e)

    # Final DB sync to private storage channel
    await save_db(app.bot)

    # Stop background worker
    await TASK_QUEUE.put(None)
    watchdog_task.cancel()
    try:
        await asyncio.wait_for(worker_task, timeout=10)
    except Exception:
        pass

    # Trigger next GitHub Actions run if handoff triggered
    if HANDOFF_IN_PROGRESS and GH_PAT and GITHUB_REPOSITORY:
        await asyncio.sleep(2)
        ok, msg = await trigger_next_github_run()
        logger.info("Next GitHub Actions workflow trigger: %s (%s)", ok, msg)
        if not ok:
            for aid in ADMIN_IDS:
                try:
                    await app.bot.send_message(
                        aid, f"⚠️ Next 6h GitHub run trigger failed: {msg}\nBackup cron agle cycle me chala dega."
                    )
                except Exception:
                    pass

    await app.stop()
    await app.shutdown()
    logger.info("%s shut down cleanly.", BRAND_NAME)


if __name__ == "__main__":
    asyncio.run(main())
