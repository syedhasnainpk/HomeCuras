from celery import shared_task
from django.core.mail import send_mail
from django.conf import settings


@shared_task(bind=True, max_retries=3, default_retry_delay=30)
def send_email_notification(self, subject, message, recipient_email):
    """Send a transactional email asynchronously."""
    try:
        send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[recipient_email],
            fail_silently=False,
        )
        return f'Email sent to {recipient_email}'
    except Exception as exc:  # noqa
        raise self.retry(exc=exc)


@shared_task
def dispatch_notification(recipient_id, notification_type, title, body='', url=''):
    """Create an in-app notification and (best-effort) email it."""
    from django.contrib.auth import get_user_model
    from .models import Notification
    from channels.layers import get_channel_layer
    from asgiref.sync import async_to_sync

    User = get_user_model()
    try:
        recipient = User.objects.get(pk=recipient_id)
    except User.DoesNotExist:
        return 'recipient not found'

    notif = Notification.objects.create(
        recipient=recipient,
        notification_type=notification_type,
        title=title,
        body=body,
        url=url,
    )

    # Push real-time unread count over the user's WebSocket group.
    channel_layer = get_channel_layer()
    if channel_layer is not None:
        unread = Notification.objects.filter(recipient=recipient, is_read=False).count()
        async_to_sync(channel_layer.group_send)(
            f'notifications_{recipient.id}',
            {
                'type': 'notify',
                'title': title,
                'body': body,
                'url': url,
                'unread': unread,
            },
        )

    # Email (queued separately so it can retry independently).
    if recipient.email:
        send_email_notification.delay(
            subject=title,
            message=body or title,
            recipient_email=recipient.email,
        )
    return f'notification {notif.id} dispatched'
