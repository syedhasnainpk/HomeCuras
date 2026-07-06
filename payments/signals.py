from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from care.models import Booking
from notifications.services import notify
from . import services


@receiver(pre_save, sender=Booking)
def _cache_status(sender, instance, **kwargs):
    if instance.pk:
        try:
            instance._pay_old_status = sender.objects.get(pk=instance.pk).status
        except sender.DoesNotExist:
            instance._pay_old_status = None
    else:
        instance._pay_old_status = None


@receiver(post_save, sender=Booking)
def handle_booking_payment(sender, instance, created, **kwargs):
    old = getattr(instance, '_pay_old_status', None)
    if created or old == instance.status:
        return

    receiver_user = instance.care_request.receiver

    # Authorize payment when the carer accepts the booking.
    if instance.status == 'accepted':
        payment = services.create_payment_for_booking(instance, receiver_user)
        notify(
            receiver_user, 'payment',
            'Payment authorization required',
            f'Authorize ${payment.amount} to confirm "{instance.care_request.title}".',
            f'/payments/booking/{instance.id}/checkout/',
        )

    # Capture funds once the work is completed.
    elif instance.status == 'completed':
        payment = getattr(instance, 'payment', None)
        if payment and payment.status in ('requires_capture', 'requires_payment'):
            services.capture_payment(payment)
            notify(
                instance.carer.user, 'payment',
                'Payment released',
                f'${payment.carer_payout} has been released to you for "{instance.care_request.title}".',
                '/payments/history/',
            )

    # Refund/cancel authorization if the booking is cancelled or rejected.
    elif instance.status in ('cancelled', 'rejected'):
        payment = getattr(instance, 'payment', None)
        if payment and payment.status not in ('succeeded', 'refunded'):
            services.refund_payment(payment)
