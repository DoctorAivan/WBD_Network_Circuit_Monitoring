import logging
import threading
from datetime import timezone as dt_timezone
from django.core.mail import send_mail
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)


def _get_html_alert_template_fun(circuit_target, source_host, event_type, noti_title, noti_msg):
    color_map = {
        "outage": "#ef4444",
        "failover": "#f59e0b",
        "recovery": "#10b981",
        "info": "#3b82f6",
    }
    color = color_map.get(event_type.lower(), "#3b82f6")
    now_utc = timezone.now()
    if timezone.is_aware(now_utc):
        now_utc = now_utc.astimezone(dt_timezone.utc)
    else:
        now_utc = timezone.make_aware(now_utc, dt_timezone.utc)

    formatted_date = now_utc.strftime("%A %d %B %Y")
    utc_time = now_utc.strftime("%H:%M:%S")
    dashboard_url = f"{settings.FRONTEND_URL.rstrip('/')}/dashboard"

    return f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <style>
        body {{
            font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif;
            background-color: #f3f4f6;
            margin: 0;
            padding: 20px;
            color: #1f2937;
        }}
        .container {{
            max-width: 600px;
            margin: 0 auto;
            background: #ffffff;
            border-radius: 12px;
            overflow: hidden;
            box-shadow: 0 4px 6px rgba(0, 0, 0, 0.05);
            border: 1px solid #e5e7eb;
        }}
        .header {{
            background-color: #1e3a8a;
            color: #ffffff;
            padding: 24px;
            text-align: center;
            border-bottom: 4px solid {color};
        }}
        .header h1 {{
            margin: 0;
            font-size: 20px;
            font-weight: 700;
            letter-spacing: 0.5px;
            text-transform: uppercase;
        }}
        .content {{
            padding: 32px 24px;
        }}
        .alert-box {{
            background-color: {color}10;
            border-left: 4px solid {color};
            padding: 16px;
            border-radius: 6px;
            margin-bottom: 24px;
        }}
        .alert-box p {{
            margin: 0;
            font-size: 15px;
            line-height: 1.6;
            color: #1f2937;
        }}
        .info-table {{
            width: 100%;
            border-collapse: collapse;
            margin-top: 16px;
        }}
        .info-table td {{
            padding: 10px 12px;
            border-bottom: 1px solid #f3f4f6;
            font-size: 14px;
        }}
        .info-table tr:last-child td {{
            border-bottom: none;
        }}
        .label {{
            color: #6b7280;
            font-weight: 500;
            width: 35%;
        }}
        .value {{
            font-weight: 600;
            color: #111827;
        }}
        .footer {{
            background-color: #f9fafb;
            padding: 16px 24px;
            text-align: center;
            font-size: 12px;
            color: #9ca3af;
            border-top: 1px solid #e5e7eb;
        }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>Network Circuit Monitoring</h1>
        </div>
        <div class="content">
            <div class="alert-box">
                <p><strong>{noti_title}</strong></p>
                <p style="margin-top: 8px;">{noti_msg}</p>
            </div>

            <h3 style="margin-top: 0; margin-bottom: 12px; font-size: 16px; color: #1e3a8a;">Circuit Details</h3>
            <table class="info-table">
                <tr>
                    <td class="label">Circuit Target</td>
                    <td class="value">{circuit_target}</td>
                </tr>
                <tr>
                    <td class="label">Source Host</td>
                    <td class="value"><code>{source_host}</code></td>
                </tr>
                <tr>
                    <td class="label">Alert Level</td>
                    <td class="value"><span style="color: {color}; text-transform: uppercase;">{event_type}</span></td>
                </tr>
                <tr>
                    <td class="label">Date</td>
                    <td class="value">{formatted_date}</td>
                </tr>
                <tr>
                    <td class="label">Time</td>
                    <td class="value">{utc_time} UTC</td>
                </tr>
            </table>
            <div style="text-align: center; margin-top: 28px;">
                <a href="{dashboard_url}" style="display: inline-block; background-color: #1e3a8a; color: #ffffff; text-decoration: none; padding: 12px 24px; border-radius: 8px; font-weight: 600; font-size: 14px;">
                    Open Dashboard
                </a>
            </div>
        </div>
        <div class="footer">
            <p>Network Circuit Monitoring - Copyright © 2026 Skydance</p>
        </div>
    </div>
</body>
</html>"""


def send_async_alert_email_fun(subject, message, circuit_target, source_host, event_type, noti_title):
    """Asynchronously send a styled HTML alert email via corporate SMTP relay."""
    if not settings.ALERT_EMAIL_RECIPIENTS:
        logger.info("No alert email recipients configured. Skipping email dispatch.")
        return

    html_content = _get_html_alert_template_fun(
        circuit_target=circuit_target,
        source_host=source_host,
        event_type=event_type,
        noti_title=noti_title,
        noti_msg=message,
    )

    def send_email_task_fun():
        try:
            send_mail(
                subject=subject,
                message=message,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=settings.ALERT_EMAIL_RECIPIENTS,
                html_message=html_content,
                fail_silently=False,
            )
            logger.info(f"Alert email successfully sent to: {settings.ALERT_EMAIL_RECIPIENTS}")
        except Exception as exc:
            logger.error(f"Error sending alert email to {settings.ALERT_EMAIL_RECIPIENTS}: {exc}")

    thread = threading.Thread(target=send_email_task_fun)
    thread.daemon = False
    thread.start()
