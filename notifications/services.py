"""Single entry point other apps use to fire a notification."""
from .tasks import dispatch_notification


def notify(recipient, notification_type, title, body='', url=''):
    """Queue a notification (Celery). Falls back to eager mode in dev."""
    recipient_id = getattr(recipient, 'id', recipient)
    dispatch_notification.delay(
        recipient_id=recipient_id,
        notification_type=notification_type,
        title=title,
        body=body,
        url=url,
    )
