from django.db.models.signals import post_save
from django.dispatch import receiver
from channels.layers import get_channel_layer
from asgiref.sync import async_to_sync

from .models import CareRequest, Booking


@receiver(post_save, sender=CareRequest)
def broadcast_new_request(sender, instance, created, **kwargs):
    """Push a brand-new care request out to every online carer of that
    category in real time — this is what lets caregivers see a request the
    moment a patient posts it, without refreshing the page."""
    if not created:
        return

    channel_layer = get_channel_layer()
    if channel_layer is None:
        return

    async_to_sync(channel_layer.group_send)(
        f'care_feed_{instance.required_carer_type}',
        {
            'type': 'new_request',
            'id': instance.id,
            'title': instance.title,
            'description': instance.description[:140],
            'location': instance.location,
            'latitude': instance.latitude,
            'longitude': instance.longitude,
            'budget': str(instance.budget) if instance.budget else None,
            'carer_type_display': instance.get_required_carer_type_display(),
            'detail_url': f'/care/request/{instance.id}/',
            'bid_url': f'/care/request/{instance.id}/bid/',
        },
    )


@receiver(post_save, sender=Booking)
def broadcast_new_quote(sender, instance, created, **kwargs):
    """Push a new (or updated) quote straight to the patient viewing that
    request's detail page — so it appears live without a refresh, mirroring
    the carer's real-time request feed."""
    channel_layer = get_channel_layer()
    if channel_layer is None:
        return

    carer = instance.carer
    async_to_sync(channel_layer.group_send)(
        f'quotes_{instance.care_request_id}',
        {
            'type': 'quote_update',
            'booking_id': instance.id,
            'is_new': created,
            'carer_id': carer.id,
            'carer_name': carer.user.name,
            'category_display': carer.get_category_display(),
            'rating': carer.average_rating,
            'review_count': carer.total_reviews,
            'years_of_experience': carer.years_of_experience,
            'profile_picture': carer.profile_picture.url if carer.profile_picture else None,
            'bid_amount': str(instance.bid_amount) if instance.bid_amount else None,
            'status': instance.status,
            'status_display': instance.get_status_display(),
            'profile_url': f'/care/carers/{carer.id}/',
            'distance_km': instance.care_request.distance_km_to(carer),
        },
    )
