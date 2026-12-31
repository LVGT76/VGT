"""Envio de e-mail por SMTP (configurado por variáveis de ambiente)."""
import os
import smtplib
import ssl
from email.message import EmailMessage


class MailError(Exception):
    pass


class SmtpMailer:
    def __init__(self, env=os.environ):
        self.host = env.get("SMTP_HOST", "")
        self.port = int(env.get("SMTP_PORT", "587"))
        self.user = env.get("SMTP_USER", "")
        self.password = env.get("SMTP_PASS", "")
        self.sender = env.get("SMTP_FROM", "") or self.user

    @property
    def configured(self):
        return bool(self.host and self.sender)

    def send(self, to, subject, body, attachment=None, filename="documento.pdf"):
        if not self.configured:
            raise MailError("E-mail não configurado (defina SMTP_HOST e SMTP_FROM).")
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = self.sender, to, subject
        msg.set_content(body)
        if attachment:
            msg.add_attachment(attachment, maintype="application", subtype="pdf", filename=filename)
        try:
            if self.port == 465:
                s = smtplib.SMTP_SSL(self.host, self.port, timeout=20, context=ssl.create_default_context())
            else:
                s = smtplib.SMTP(self.host, self.port, timeout=20)
                s.starttls(context=ssl.create_default_context())
            with s:
                if self.user:
                    s.login(self.user, self.password)
                s.send_message(msg)
        except (OSError, smtplib.SMTPException) as e:
            raise MailError(f"Falha no envio: {e}")
