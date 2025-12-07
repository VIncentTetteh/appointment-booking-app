from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
import logging

logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler()


def start_scheduler():
    scheduler.start()
    logger.info("Scheduler started")


def schedule_daily_reminders(task_func):
    scheduler.add_job(
        task_func,
        CronTrigger(hour=7, minute=0),
        id="daily_reminders",
        replace_existing=True,
    )
