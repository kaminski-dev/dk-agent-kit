import email.message
import smtplib


class Mailer:
    def __init__(self, host, sender="rooms@office.example"):
        self.host, self.sender = host, sender

    def send(self, to, subject, text):
        message = email.message.EmailMessage()
        message["From"], message["To"], message["Subject"] = self.sender, to, subject
        message.set_content(text)
        with smtplib.SMTP(self.host) as smtp:
            smtp.send_message(message)
