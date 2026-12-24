import logging
from datetime import timedelta
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.utils import timezone as dj_timezone

from api.models import CircuitAlertState, CircuitNotification
from api.serializers import CircuitNotificationSerializer
from api.services.email_service import send_async_alert_email_fun

logger = logging.getLogger(__name__)

PROTECTED_PERSISTENCE = timedelta(hours=1)
EMAIL_COOLDOWN = timedelta(minutes=5)


def _broadcast_notification_fun(notification):
    try:
        channel_layer = get_channel_layer()
        if not channel_layer:
            return
        payload = CircuitNotificationSerializer(notification).data
        async_to_sync(channel_layer.group_send)(
            "circuit_notifications",
            {
                "type": "send_circuit_notification",
                "payload": payload,
            },
        )
    except Exception as exc:
        logger.error(f"Error broadcasting circuit notification via WebSocket: {exc}")


def broadcast_logs_updated_fun(inserted_count):
    try:
        channel_layer = get_channel_layer()
        if not channel_layer:
            return
        async_to_sync(channel_layer.group_send)(
            "circuit_notifications",
            {
                "type": "send_circuit_notification",
                "payload": {
                    "event": "logs_updated",
                    "inserted": inserted_count,
                },
            },
        )
    except Exception as exc:
        logger.error(f"Error broadcasting logs_updated via WebSocket: {exc}")


def _can_send_email_fun(state, now_time):
    if not state.last_email_sent_at:
        return True
    return (now_time - state.last_email_sent_at) >= EMAIL_COOLDOWN


def _dispatch_alert_fun(state, circuit, source_host, event_type, title, message, now_time):
    notification = CircuitNotification.objects.create(
        circuit=circuit,
        source_host=source_host,
        notification_type=event_type,
        title=title,
        message=message,
    )
    _broadcast_notification_fun(notification)

    if _can_send_email_fun(state, now_time):
        subject = f"[Circuit Status] {title} - {circuit.target_host}"
        send_async_alert_email_fun(
            subject=subject,
            message=message,
            circuit_target=circuit.target_host,
            source_host=source_host,
            event_type=event_type,
            noti_title=title,
        )
        state.last_email_sent_at = now_time


def _normalize_timestamp_fun(ts):
    if ts and dj_timezone.is_aware(ts):
        return ts.replace(tzinfo=None)
    return ts


def evaluate_circuit_alerts_fun(logs_batch):
    """Evaluate alert rules for newly ingested ServerLog entries."""
    if not logs_batch:
        return

    grouped_logs = {}
    for log_item in logs_batch:
        pair_key = (log_item.source_host, log_item.circuit_id)
        grouped_logs.setdefault(pair_key, []).append(log_item)

    now_time = _normalize_timestamp_fun(dj_timezone.now())

    for (source_host, _circuit_id), pair_logs in grouped_logs.items():
        pair_logs.sort(key=lambda item: item.timestamp)
        circuit = pair_logs[0].circuit

        state, created = CircuitAlertState.objects.get_or_create(
            source_host=source_host,
            circuit=circuit,
            defaults={
                "current_status": "p2p_ok" if circuit.circuit_type == "point_to_point" else "worker",
                "status_since": _normalize_timestamp_fun(pair_logs[0].timestamp),
                "last_log_timestamp": None,
                "alert_active": False,
            },
        )

        for log_item in pair_logs:
            log_ts = _normalize_timestamp_fun(log_item.timestamp)

            if not created and state.last_log_timestamp and log_ts <= state.last_log_timestamp:
                continue

            if circuit.circuit_type == "point_to_point":
                if log_item.min_value == 0:
                    if created or state.current_status != "p2p_zero":
                        state.current_status = "p2p_zero"
                        state.status_since = log_ts
                        state.alert_active = True
                        _dispatch_alert_fun(
                            state=state,
                            circuit=circuit,
                            source_host=source_host,
                            event_type="outage",
                            title="Point to Point Link Down",
                            message=(
                                f"Circuit {circuit.target_host} ({source_host}) reported 0 ms. "
                                f"Point to Point link outage detected."
                            ),
                            now_time=now_time,
                        )
                else:
                    if not created and state.current_status == "p2p_zero":
                        state.current_status = "p2p_ok"
                        state.status_since = log_ts
                        state.alert_active = False
                        _dispatch_alert_fun(
                            state=state,
                            circuit=circuit,
                            source_host=source_host,
                            event_type="recovery",
                            title="Point to Point Link Recovered",
                            message=(
                                f"Circuit {circuit.target_host} ({source_host}) returned to normal "
                                f"with min latency {log_item.min_value} ms."
                            ),
                            now_time=now_time,
                        )
                    elif created:
                        state.current_status = "p2p_ok"
                        state.status_since = log_ts
                        state.alert_active = False
            else:
                new_status = "worker" if log_item.min_value <= circuit.range_down else "protected"

                if created:
                    state.current_status = new_status
                    state.status_since = log_ts
                    state.alert_active = False
                elif new_status == "protected":
                    if state.current_status != "protected":
                        state.current_status = "protected"
                        state.status_since = log_ts
                        state.alert_active = False
                    elif not state.alert_active and state.status_since and (log_ts - state.status_since) >= PROTECTED_PERSISTENCE:
                        state.alert_active = True
                        _dispatch_alert_fun(
                            state=state,
                            circuit=circuit,
                            source_host=source_host,
                            event_type="failover",
                            title="Circuit in Protected Mode (> 1 Hour)",
                            message=(
                                f"Circuit {circuit.target_host} ({source_host}) has remained in protected mode "
                                f"for over 1 hour (min: {log_item.min_value} ms, threshold: {circuit.range_down} ms)."
                            ),
                            now_time=now_time,
                        )
                else:
                    if state.current_status == "protected":
                        was_alert_active = state.alert_active
                        state.current_status = "worker"
                        state.status_since = log_ts
                        state.alert_active = False
                        if was_alert_active:
                            _dispatch_alert_fun(
                                state=state,
                                circuit=circuit,
                                source_host=source_host,
                                event_type="recovery",
                                title="Circuit Restored to Worker Mode",
                                message=(
                                    f"Circuit {circuit.target_host} ({source_host}) returned from protected mode "
                                    f"to worker mode (min: {log_item.min_value} ms, threshold: {circuit.range_down} ms)."
                                ),
                                now_time=now_time,
                            )
                    else:
                        state.current_status = "worker"

            state.last_log_timestamp = log_ts
            created = False

        state.save()
