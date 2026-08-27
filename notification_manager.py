import logging
import os
import smtplib
from email.message import EmailMessage
import requests
from dotenv import load_dotenv
from twilio.base.exceptions import TwilioRestException
from twilio.rest import Client
from retry_utils import retry_on_failure

load_dotenv()

logger = logging.getLogger(__name__)


class NotificationManager:

    def __init__(self):
        self.smtp_address = os.environ.get("EMAIL_PROVIDER_SMTP_ADDRESS")
        self.email = os.environ.get("MY_EMAIL")
        self.email_password = os.environ.get("MY_EMAIL_PASSWORD")

        account_sid = os.environ.get("TWILIO_ACCOUNT_SID")
        auth_token = os.environ.get("TWILIO_AUTH_TOKEN")

        if account_sid and auth_token:
            self.client = Client(account_sid, auth_token)
        else:
            self.client = None
            logger.warning("Twilio credentials missing; SMS and WhatsApp notifications are disabled.")

    @retry_on_failure(
        max_attempts=3,
        delay_seconds=2,
        backoff=2,
        exceptions=(TwilioRestException, requests.exceptions.RequestException, OSError)
    )
    def send_sms(self, message_body):
        if not self.client:
            logger.error("Cannot send SMS: Twilio client is not initialized.")
            return None

        message = self.client.messages.create(
            from_=os.environ.get("TWILIO_NO"),
            body=message_body,
            to=os.environ.get("MY_PHONE_NO")
        )
        logger.info(f"SMS sent successfully. SID: {message.sid}")
        return message.sid

    @retry_on_failure(
        max_attempts=3,
        delay_seconds=2,
        backoff=2,
        exceptions=(TwilioRestException, requests.exceptions.RequestException, OSError)
    )
    def send_whatsapp(self, message_body):
        if not self.client:
            logger.error("Cannot send WhatsApp: Twilio client is not initialized.")
            return None

        message = self.client.messages.create(
            from_=f'whatsapp:{os.environ.get("TWILIO_NO")}',
            body=message_body,
            to=f'whatsapp:{os.environ.get("MY_WHATSAPP_NO")}'
        )
        logger.info(f"WhatsApp message sent successfully. SID: {message.sid}")
        return message.sid

    @retry_on_failure(
        max_attempts=3,
        delay_seconds=2,
        backoff=2,
        exceptions=(smtplib.SMTPException, OSError)
    )
    def _connect_and_login(self):
        # Defaulting to standard TLS port 587
        connection = smtplib.SMTP(self.smtp_address, port=587, timeout=10)
        connection.starttls()
        connection.login(self.email, self.email_password)
        logger.info("Connected and authenticated with the SMTP server.")
        return connection

    def send_emails(self, email_list, email_body):

        if not self.email or not self.email_password or not self.smtp_address:
            logger.error("Cannot send email: SMTP configuration missing in .env file.")
            return

        try:
            connection = self._connect_and_login()
        except (smtplib.SMTPException, OSError) as e:
            logger.error(f"Could not connect to the SMTP server to send emails: {e}")
            return

        sent, failed = 0, 0
        with connection:
            for recipient in email_list:
                try:
                    msg = EmailMessage()
                    msg["Subject"] = "New Low Price Flight Alert!"
                    msg["From"] = self.email
                    msg["To"] = recipient
                    msg.set_content(email_body)

                    connection.send_message(msg)
                    sent += 1
                    logger.info(f"Email sent to {recipient}.")
                except smtplib.SMTPException as e:
                    failed += 1
                    logger.error(f"Failed to send email to {recipient}: {e}")

        logger.info(f"send_emails() finished: {sent} sent, {failed} failed.")