"""E-post via SMTP (t.ex. Gmail). Lösenordet läses från miljövariabel – aldrig från config-filen.

Gmail: aktivera tvåstegsverifiering och skapa ett *applösenord* (16 tecken) på
https://myaccount.google.com/apppasswords. Sätt sedan:
    EMAIL_USER=din.avsandare@gmail.com
    EMAIL_APP_PASSWORD=xxxxxxxxxxxxxxxx
"""
from __future__ import annotations

import os
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path


class MailNotConfigured(RuntimeError):
    pass


def send_mail(cfg, subject: str, html_body: str, text_body: str = "",
              inline_images: dict[str, Path] | None = None,
              attachments: list[Path] | None = None, to: str | None = None) -> str:
    e = cfg.get_path("email", {})
    user = os.environ.get(e.get("user_env", "EMAIL_USER"), "")
    pwd = os.environ.get(e.get("password_env", "EMAIL_APP_PASSWORD"), "")
    to = to or os.environ.get(e.get("to_env", "EMAIL_TO"), "") or e.get("to", "")
    if not (user and pwd and to):
        raise MailNotConfigured(
            "E-post ej konfigurerad: sätt EMAIL_TO, EMAIL_USER och EMAIL_APP_PASSWORD i .env")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = e.get("from_name", "Investeringsagenter") + f" <{user}>"
    msg["To"] = to
    msg.set_content(text_body or "Öppna mejlet i HTML-läge för att se rapporten.")
    msg.add_alternative(html_body, subtype="html")
    html_part = msg.get_payload()[-1]
    for cid, path in (inline_images or {}).items():
        if Path(path).exists():
            html_part.add_related(Path(path).read_bytes(), "image", "png", cid=f"<{cid}>",
                                  filename=Path(path).name)
    for a in attachments or []:
        a = Path(a)
        sub = "html" if a.suffix == ".html" else "octet-stream"
        maintype = "text" if sub == "html" else "application"
        msg.add_attachment(a.read_bytes(), maintype=maintype, subtype=sub, filename=a.name)

    host, port = e.get("smtp_host", "smtp.gmail.com"), int(e.get("smtp_port", 587))
    ctx = ssl.create_default_context()
    with smtplib.SMTP(host, port, timeout=60) as s:
        s.starttls(context=ctx)
        s.login(user, pwd)
        s.send_message(msg)
    return to
