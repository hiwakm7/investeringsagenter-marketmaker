"""Notiser till dig: e-post, push till mobilen (ntfy) och/eller Slack/Discord-webhook.

Alla nya händelser i en körning samlas i ETT meddelande så att du inte får 30 mejl på en gång.
"""
from __future__ import annotations

import html
import logging
import os

import requests

from .mailer import MailNotConfigured, send_mail

log = logging.getLogger("notiser")


def notify(cfg, title: str, lines: list[str], priority: str = "default", bullets: bool = True) -> dict:
    n = dict(cfg.get_path("notify", {}))
    n["ntfy_topic"] = os.environ.get("NTFY_TOPIC") or n.get("ntfy_topic", "")   # miljövariabel går före config
    sent: dict = {}
    if not lines:
        return sent
    text = "\n".join(f"• {l}" if bullets else l for l in lines)
    if n.get("ntfy_topic"):
        try:
            # JSON-publicering hanterar å/ä/ö korrekt i både titel och text
            requests.post(n.get("ntfy_server", "https://ntfy.sh").rstrip("/"), timeout=15,
                          json={"topic": n["ntfy_topic"], "title": title, "message": text[:3900],
                                "priority": 4 if priority == "high" else 3, "tags": ["chart_with_upwards_trend"]})
            sent["ntfy"] = True
        except requests.RequestException as e:
            log.warning("ntfy misslyckades: %s", e)
    if n.get("webhook"):
        try:
            requests.post(n["webhook"], json={"text": f"*{title}*\n{text}", "content": f"**{title}**\n{text}"}, timeout=15)
            sent["webhook"] = True
        except requests.RequestException as e:
            log.warning("Webhook misslyckades: %s", e)
    if n.get("email", True):
        body = "<h3>" + html.escape(title) + "</h3><ul>" + "".join(f"<li>{html.escape(l)}</li>" for l in lines) + \
               "</ul><p><small>Investeringsagenter – automatisk notis, inte finansiell rådgivning.</small></p>"
        try:
            send_mail(cfg, title, body, text)
            sent["email"] = True
        except MailNotConfigured as e:
            log.info("E-postnotis hoppades över: %s", e)
        except OSError as e:
            log.warning("E-postnotis misslyckades: %s", e)
    return sent
