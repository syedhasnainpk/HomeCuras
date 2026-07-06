from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from django.urls import reverse

from care.models import Booking, Review
from .services import notify


@receiver(pre_save, sender=Booking)
def _cache_old_booking_status(sender, instance, **kwargs):
    if instance.pk:
        try:
            instance._old_status = sender.objects.get(pk=instance.pk).status
        except sender.DoesNotExist:
            instance._old_status = None
    else:
        instance._old_status = None


@receiver(post_save, sender=Booking)
def booking_notifications(sender, instance, created, **kwargs):
    receiver_user = instance.care_request.receiver
    carer_user = instance.carer.user
    url = reverse('care:request_detail', args=[instance.care_request.id])

    if created:
        # Receiver gets notified of a new quote (bid) from a carer.
        amount = f'${instance.bid_amount}' if instance.bid_amount else 'a quote'
        notify(
            receiver_user, 'booking',
            'New quote received',
            f'{carer_user.name} quoted {amount} for "{instance.care_request.title}".',
            url,
        )
        return

    old = getattr(instance, '_old_status', None)
    if old == instance.status:
        return

    if instance.status == 'accepted':
        # Carer's quote was accepted by the receiver.
        notify(
            carer_user, 'booking',
            'Your quote was accepted',
            f'{receiver_user.name} accepted your quote for "{instance.care_request.title}".',
            url,
        )
    elif instance.status == 'rejected':
        notify(
            carer_user, 'booking',
            'Your quote was declined',
            f'{receiver_user.name} declined your quote for "{instance.care_request.title}".',
            url,
        )
    elif instance.status == 'completed':
        notify(
            carer_user, 'booking',
            'Booking completed',
            f'"{instance.care_request.title}" was marked complete. Payment will be released.',
            url,
        )


@receiver(post_save, sender=Review)
def review_notifications(sender, instance, created, **kwargs):
    if not created:
        return
    notify(
        instance.carer.user, 'review',
        'New review received',
        f'{instance.reviewer.name} rated you {instance.rating}/5.',
        reverse('care:carer_profile', args=[instance.carer.id]),
    )
