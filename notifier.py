import os
import logging
import smtplib
from email.message import EmailMessage

# For SendGrid fallback
import requests

def send_email(to_email, subject, body):
    """Send an email using SMTP, with a fallback to SendGrid API if configured."""
    smtp_host = os.getenv('SMTP_HOST')
    smtp_port = os.getenv('SMTP_PORT', 587)
    smtp_user = os.getenv('SMTP_USER')
    smtp_pass = os.getenv('SMTP_PASS')
    from_email = os.getenv('FROM_EMAIL', 'noreply@omnischeduler.com')
    
    sendgrid_key = os.getenv('SENDGRID_API_KEY')

    if smtp_host and smtp_user and smtp_pass:
        try:
            msg = EmailMessage()
            msg.set_content(body)
            msg['Subject'] = subject
            msg['From'] = from_email
            msg['To'] = to_email

            with smtplib.SMTP(smtp_host, int(smtp_port)) as server:
                server.starttls()
                server.login(smtp_user, smtp_pass)
                server.send_message(msg)
            logging.info(f"Email sent successfully to {to_email} via SMTP.")
            return True
        except Exception as e:
            logging.error(f"Failed to send email via SMTP to {to_email}: {e}")
            # Fall back to SendGrid if configured
    
    if sendgrid_key:
        try:
            url = "https://api.sendgrid.com/v3/mail/send"
            headers = {
                "Authorization": f"Bearer {sendgrid_key}",
                "Content-Type": "application/json"
            }
            data = {
                "personalizations": [{"to": [{"email": to_email}]}],
                "from": {"email": from_email},
                "subject": subject,
                "content": [{"type": "text/plain", "value": body}]
            }
            response = requests.post(url, headers=headers, json=data)
            if response.status_code in (200, 202):
                logging.info(f"Email sent successfully to {to_email} via SendGrid.")
                return True
            else:
                logging.error(f"SendGrid API error: {response.status_code} - {response.text}")
        except Exception as e:
            logging.error(f"Failed to send email via SendGrid to {to_email}: {e}")
            
    if not smtp_host and not sendgrid_key:
        logging.warning(f"Email notifications not configured. Would have sent '{subject}' to {to_email}.")
    
    return False

def notify_post_published(user_email, platform, post_preview):
    subject = f"Your post was published to {platform.capitalize()}!"
    body = f"Great news!\n\nYour post has been successfully published to {platform.capitalize()}.\n\nPreview: {post_preview[:50]}...\n\nLogin to OmniScheduler to view your analytics."
    return send_email(user_email, subject, body)

def notify_post_failed(user_email, platform, post_preview, reason):
    subject = f"Action Required: Your post to {platform.capitalize()} failed"
    body = f"Uh oh.\n\nWe tried to publish your scheduled post to {platform.capitalize()}, but it failed.\n\nPreview: {post_preview[:50]}...\n\nReason: {reason}\n\nPlease login to OmniScheduler to retry or fix the issue."
    return send_email(user_email, subject, body)

def notify_password_reset(user_email, reset_link):
    subject = "Password Reset Request"
    body = f"You requested a password reset for OmniScheduler.\n\nClick the link below to reset your password:\n{reset_link}\n\nIf you did not request this, please ignore this email."
    return send_email(user_email, subject, body)
