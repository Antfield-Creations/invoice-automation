import os
import smtplib
import ssl
from dataclasses import dataclass
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from pathlib import Path
from typing import Mapping, Optional


@dataclass
class SmtpConfig:
    host: str
    port: int
    username: Optional[str]
    password: Optional[str]
    use_tls: bool  # STARTTLS
    # Verify the server certificate during STARTTLS. Bridge on localhost uses a
    # self-signed certificate, so set SMTP_TLS_VERIFY=0 there.
    tls_verify: bool = True

    @classmethod
    def from_env(cls, environ: Mapping[str, str] = os.environ) -> 'SmtpConfig':
        """SMTP settings come from the environment so secrets never touch the repo.

        Defaults target a local Proton Mail Bridge (127.0.0.1:1025, no TLS,
        no login). Set SMTP_TLS=1 + SMTP_TLS_VERIFY=0 + SMTP_USER/SMTP_PASSWORD
        for Bridge (STARTTLS, self-signed cert), or point at an SMTP submission
        token on smtp.protonmail.ch:587 with verification left on.
        """
        return cls(
            host=environ.get('SMTP_HOST') or '127.0.0.1',
            port=int(environ.get('SMTP_PORT') or '1025'),
            username=environ.get('SMTP_USER') or None,
            password=environ.get('SMTP_PASSWORD') or None,
            use_tls=(environ.get('SMTP_TLS') or '0') == '1',
            tls_verify=(environ.get('SMTP_TLS_VERIFY') or '1') == '1',
        )


def build_message(
    *,
    sender_name: str,
    sender_email: str,
    recipient_name: str,
    recipient_email: str,
    subject: str,
    body: str,
    pdf_path: str | Path,
    invoice_id: str,
) -> MIMEMultipart:
    """Build the invoice mail. The PDF is attached under the invoice id."""
    message = MIMEMultipart()
    message['From'] = formataddr((sender_name, sender_email))
    message['To'] = formataddr((recipient_name, recipient_email))
    message['Subject'] = subject
    message.attach(MIMEText(body, 'plain', 'utf-8'))

    with open(pdf_path, 'rb') as f:
        attachment = MIMEApplication(f.read(), _subtype='pdf')
    attachment.add_header('Content-Disposition', 'attachment', filename=f'{invoice_id}.pdf')
    message.attach(attachment)
    return message


def send_message(smtp: SmtpConfig, message: MIMEMultipart) -> None:
    with smtplib.SMTP(smtp.host, smtp.port) as server:
        if smtp.use_tls:
            context = ssl.create_default_context()
            if not smtp.tls_verify:
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
            server.starttls(context=context)
        if smtp.username is not None:
            server.login(smtp.username, smtp.password or '')
        server.send_message(message)
