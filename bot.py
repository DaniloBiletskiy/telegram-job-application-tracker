#!/usr/bin/env python3
"""Telegram Job Application Tracker Bot."""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import Application, CommandHandler, ContextTypes

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

DATA_FILE = Path(__file__).with_name("jobs.json")

STATUS_APPLIED = "applied"
STATUS_INTERVIEW = "interview"
STATUS_REJECTED = "rejected"
STATUS_OFFER = "offer"

STATUS_EMOJI = {
    STATUS_APPLIED: "📝",
    STATUS_INTERVIEW: "🎯",
    STATUS_REJECTED: "❌",
    STATUS_OFFER: "🎉",
}

STATUS_LABEL = {
    STATUS_APPLIED: "Applied",
    STATUS_INTERVIEW: "Interview",
    STATUS_REJECTED: "Rejected",
    STATUS_OFFER: "Offer",
}


class JobStorage:
    """JSON-backed storage with one job list per Telegram user."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._data: dict[str, list[dict[str, Any]]] = {}
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self._data = {}
            return
        try:
            with self.path.open("r", encoding="utf-8") as file:
                raw = json.load(file)
            if not isinstance(raw, dict):
                raise ValueError("jobs.json root must be an object")
            self._data = {
                str(user_id): jobs
                for user_id, jobs in raw.items()
                if isinstance(jobs, list)
            }
        except (json.JSONDecodeError, OSError, ValueError) as exc:
            logger.error("Failed to load %s: %s", self.path, exc)
            self._data = {}

    def save(self) -> None:
        try:
            with self.path.open("w", encoding="utf-8") as file:
                json.dump(self._data, file, ensure_ascii=False, indent=2)
        except OSError as exc:
            logger.error("Failed to save %s: %s", self.path, exc)
            raise

    def _user_key(self, user_id: int) -> str:
        return str(user_id)

    def get_jobs(self, user_id: int) -> list[dict[str, Any]]:
        return self._data.setdefault(self._user_key(user_id), [])

    def add_job(
        self, user_id: int, platform: str, position: str, salary: str
    ) -> dict[str, Any]:
        jobs = self.get_jobs(user_id)
        job_id = max((job["id"] for job in jobs), default=0) + 1
        job = {
            "id": job_id,
            "platform": platform,
            "position": position,
            "salary": salary,
            "status": STATUS_APPLIED,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        jobs.append(job)
        self.save()
        return job

    def get_job(self, user_id: int, number: int) -> dict[str, Any] | None:
        jobs = self.get_jobs(user_id)
        if number < 1 or number > len(jobs):
            return None
        return jobs[number - 1]

    def update_status(self, user_id: int, number: int, status: str) -> dict[str, Any] | None:
        job = self.get_job(user_id, number)
        if job is None:
            return None
        job["status"] = status
        self.save()
        return job

    def delete_job(self, user_id: int, number: int) -> dict[str, Any] | None:
        jobs = self.get_jobs(user_id)
        if number < 1 or number > len(jobs):
            return None
        removed = jobs.pop(number - 1)
        self.save()
        return removed


storage = JobStorage(DATA_FILE)


def escape_html(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def format_job(job: dict[str, Any], index: int) -> str:
    status = job.get("status", STATUS_APPLIED)
    emoji = STATUS_EMOJI.get(status, "📝")
    label = STATUS_LABEL.get(status, "Applied")
    return (
        f"<b>#{index}</b> {emoji} <b>{escape_html(job['position'])}</b>\n"
        f"   🏢 Platform: <code>{escape_html(job['platform'])}</code>\n"
        f"   💰 Salary: <code>{escape_html(job['salary'])}</code>\n"
        f"   📊 Status: {label}"
    )


def parse_job_number(args: list[str]) -> int | None:
    if len(args) != 1:
        return None
    try:
        number = int(args[0])
    except ValueError:
        return None
    if number < 1:
        return None
    return number


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message is None:
        return

    text = (
        "👋 <b>Welcome to Job Application Tracker!</b>\n\n"
        "Track freelance and job applications in one place.\n\n"
        "📌 <b>Commands</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "/start — Show this help menu\n"
        "/addjob — Add a new application\n"
        "/jobs — List all applications\n"
        "/interview — Mark as interview stage\n"
        "/rejected — Mark as rejected\n"
        "/offer — Mark as offer received\n"
        "/delete — Delete an application\n"
        "/stats — View your statistics\n\n"
        "💡 <b>Examples</b>\n"
        "<code>/addjob Upwork Translator 50$</code>\n"
        "<code>/addjob Freelancehunt Editor 1000UAH</code>\n\n"
        "Use job numbers from <code>/jobs</code> with status commands."
    )
    await update.message.reply_text(text, parse_mode=ParseMode.HTML)


async def addjob(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message is None or update.effective_user is None:
        return

    args = context.args or []
    if len(args) < 3:
        await update.message.reply_text(
            "⚠️ <b>Invalid format</b>\n\n"
            "Use:\n"
            "<code>/addjob &lt;platform&gt; &lt;position&gt; &lt;salary&gt;</code>\n\n"
            "Examples:\n"
            "<code>/addjob Upwork Translator 50$</code>\n"
            "<code>/addjob Freelancehunt Editor 1000UAH</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    platform = args[0].strip()
    salary = args[-1].strip()
    position = " ".join(args[1:-1]).strip()

    if not platform or not position or not salary:
        await update.message.reply_text(
            "⚠️ Platform, position, and salary cannot be empty.",
            parse_mode=ParseMode.HTML,
        )
        return

    try:
        job = storage.add_job(update.effective_user.id, platform, position, salary)
    except OSError:
        await update.message.reply_text(
            "❌ Could not save your application. Please try again later."
        )
        return

    jobs = storage.get_jobs(update.effective_user.id)
    index = len(jobs)

    await update.message.reply_text(
        "✅ <b>Application added!</b>\n\n"
        f"{format_job(job, index)}",
        parse_mode=ParseMode.HTML,
    )


async def jobs(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message is None or update.effective_user is None:
        return

    user_jobs = storage.get_jobs(update.effective_user.id)
    if not user_jobs:
        await update.message.reply_text(
            "📭 <b>No applications yet</b>\n\n"
            "Add your first one with:\n"
            "<code>/addjob Upwork Translator 50$</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    lines = [
        f"📋 <b>Your Job Applications</b> ({len(user_jobs)})\n",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    for index, job in enumerate(user_jobs, start=1):
        lines.append(format_job(job, index))
        lines.append("")

    await update.message.reply_text(
        "\n".join(lines).strip(),
        parse_mode=ParseMode.HTML,
    )


async def _update_job_status(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    status: str,
    success_title: str,
    success_emoji: str,
) -> None:
    if update.message is None or update.effective_user is None:
        return

    number = parse_job_number(context.args or [])
    if number is None:
        await update.message.reply_text(
            "⚠️ <b>Invalid job number</b>\n\n"
            "Use: <code>/jobs</code> to see numbers, then run the command again.\n"
            "Example: <code>/interview 1</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    try:
        job = storage.update_status(update.effective_user.id, number, status)
    except OSError:
        await update.message.reply_text(
            "❌ Could not save changes. Please try again later."
        )
        return

    if job is None:
        total = len(storage.get_jobs(update.effective_user.id))
        await update.message.reply_text(
            f"⚠️ Job <b>#{number}</b> not found.\n"
            f"You have {total} application(s). Use <code>/jobs</code> to list them.",
            parse_mode=ParseMode.HTML,
        )
        return

    await update.message.reply_text(
        f"{success_emoji} <b>{success_title}</b>\n\n{format_job(job, number)}",
        parse_mode=ParseMode.HTML,
    )


async def interview(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _update_job_status(
        update,
        context,
        STATUS_INTERVIEW,
        "Moved to Interview stage!",
        "🎯",
    )


async def rejected(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _update_job_status(
        update,
        context,
        STATUS_REJECTED,
        "Marked as Rejected",
        "❌",
    )


async def offer(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _update_job_status(
        update,
        context,
        STATUS_OFFER,
        "Offer received!",
        "🎉",
    )


async def delete(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message is None or update.effective_user is None:
        return

    number = parse_job_number(context.args or [])
    if number is None:
        await update.message.reply_text(
            "⚠️ <b>Invalid job number</b>\n\n"
            "Example: <code>/delete 2</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    try:
        removed = storage.delete_job(update.effective_user.id, number)
    except OSError:
        await update.message.reply_text(
            "❌ Could not delete the application. Please try again later."
        )
        return

    if removed is None:
        total = len(storage.get_jobs(update.effective_user.id))
        await update.message.reply_text(
            f"⚠️ Job <b>#{number}</b> not found.\n"
            f"You have {total} application(s).",
            parse_mode=ParseMode.HTML,
        )
        return

    await update.message.reply_text(
        "🗑️ <b>Application deleted</b>\n\n"
        f"<b>{escape_html(removed['position'])}</b> at "
        f"<code>{escape_html(removed['platform'])}</code> was removed.",
        parse_mode=ParseMode.HTML,
    )


async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message is None or update.effective_user is None:
        return

    user_jobs = storage.get_jobs(update.effective_user.id)
    total = len(user_jobs)
    interviews = sum(1 for job in user_jobs if job.get("status") == STATUS_INTERVIEW)
    rejections = sum(1 for job in user_jobs if job.get("status") == STATUS_REJECTED)
    offers = sum(1 for job in user_jobs if job.get("status") == STATUS_OFFER)
    applied = sum(1 for job in user_jobs if job.get("status") == STATUS_APPLIED)

    if total == 0:
        success_rate = 0.0
    else:
        success_rate = (offers / total) * 100

    await update.message.reply_text(
        "📊 <b>Your Statistics</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"📁 Total applications: <b>{total}</b>\n"
        f"📝 Applied: <b>{applied}</b>\n"
        f"🎯 Interviews: <b>{interviews}</b>\n"
        f"❌ Rejections: <b>{rejections}</b>\n"
        f"🎉 Offers: <b>{offers}</b>\n"
        f"🏆 Success rate: <b>{success_rate:.1f}%</b>",
        parse_mode=ParseMode.HTML,
    )


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.exception("Update %s caused error: %s", update, context.error)
    if isinstance(update, Update) and update.effective_message is not None:
        await update.effective_message.reply_text(
            "❌ Something went wrong. Please try again in a moment."
        )


def main() -> None:
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise SystemExit(
            "BOT_TOKEN environment variable is not set.\n"
            "Example (PowerShell): $env:BOT_TOKEN='your_token_here'"
        )

    application = (
        Application.builder()
        .token(token)
        .build()
    )

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", start))
    application.add_handler(CommandHandler("addjob", addjob))
    application.add_handler(CommandHandler("jobs", jobs))
    application.add_handler(CommandHandler("interview", interview))
    application.add_handler(CommandHandler("rejected", rejected))
    application.add_handler(CommandHandler("offer", offer))
    application.add_handler(CommandHandler("delete", delete))
    application.add_handler(CommandHandler("stats", stats))
    application.add_error_handler(error_handler)

    logger.info("Bot started. Press Ctrl+C to stop.")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
