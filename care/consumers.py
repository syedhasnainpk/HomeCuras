import json
from django.utils import timezone

from channels.generic.websocket import AsyncWebsocketConsumer
from channels.db import database_sync_to_async

from .rules import safe_coords


class CareFeedConsumer(AsyncWebsocketConsumer):
    """Live feed of newly posted care requests for a given carer category.
    A verified, online carer's dashboard subscribes to this and new requests
    appear instantly — no page refresh needed."""

    async def connect(self):
        self.user = self.scope['user']
        self.category = self.scope['url_route']['kwargs']['category']

        if not self.user.is_authenticated or self.user.role != 'carer':
            await self.close()
            return

        own_category = await self.get_own_category()
        if own_category != self.category or not await self.is_verified():
            await self.close()
            return

        self.group_name = f'care_feed_{self.category}'
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        if hasattr(self, 'group_name'):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def new_request(self, event):
        # A carer with an active accepted booking shouldn't see new requests
        # at all — even if they stay connected from before they got busy.
        if await self.is_busy():
            return

        # Distance is per-recipient (this carer vs. the request), so it's
        # computed here rather than baked into the broadcast payload.
        event = dict(event)
        event['distance_km'] = await self.get_distance_km(event.get('latitude'), event.get('longitude'))
        await self.send(text_data=json.dumps(event))

    @database_sync_to_async
    def get_own_category(self):
        try:
            return self.user.carer_profile.category
        except Exception:
            return None

    @database_sync_to_async
    def is_verified(self):
        try:
            return bool(self.user.carer_profile.is_verified)
        except Exception:
            return False

    @database_sync_to_async
    def is_busy(self):
        try:
            return self.user.carer_profile.has_active_booking
        except Exception:
            return False

    @database_sync_to_async
    def get_distance_km(self, req_lat, req_lng):
        from .models import haversine_km
        try:
            profile = self.user.carer_profile
        except Exception:
            return None
        if None in (profile.latitude, profile.longitude, req_lat, req_lng):
            return None
        return round(haversine_km(profile.latitude, profile.longitude, req_lat, req_lng), 1)


class QuoteFeedConsumer(AsyncWebsocketConsumer):
    """Live feed of quotes coming in on a specific care request — lets the
    patient watch new offers appear on the request-detail page without
    refreshing, the same way carers see new requests appear live."""

    async def connect(self):
        self.user = self.scope['user']
        self.request_id = self.scope['url_route']['kwargs']['request_id']

        if not self.user.is_authenticated:
            await self.close()
            return

        is_owner = await self.is_request_owner()
        if not is_owner:
            await self.close()
            return

        self.group_name = f'quotes_{self.request_id}'
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        if hasattr(self, 'group_name'):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def quote_update(self, event):
        await self.send(text_data=json.dumps(event))

    @database_sync_to_async
    def is_request_owner(self):
        from .models import CareRequest
        return CareRequest.objects.filter(
            pk=self.request_id, receiver_id=self.user.id
        ).exists()


class LocationConsumer(AsyncWebsocketConsumer):
    """Live GPS sharing between a patient and their carer, only usable once
    payment for the booking has been transferred."""

    async def connect(self):
        self.user = self.scope['user']
        self.booking_id = self.scope['url_route']['kwargs']['booking_id']

        if not self.user.is_authenticated:
            await self.close()
            return

        self.role = await self.get_role()
        if not self.role:
            await self.close()
            return

        self.group_name = f'location_{self.booking_id}'
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        if hasattr(self, 'group_name'):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def receive(self, text_data):
        try:
            data = json.loads(text_data)
            coords = safe_coords(data['lat'], data['lng'])
        except (KeyError, ValueError, TypeError, AttributeError):
            return
        if coords is None:
            return
        lat, lng = coords

        await self.save_location(lat, lng)
        await self.channel_layer.group_send(
            self.group_name,
            {
                'type': 'location_update',
                'role': self.role,
                'lat': lat,
                'lng': lng,
            },
        )

    async def location_update(self, event):
        await self.send(text_data=json.dumps(event))

    @database_sync_to_async
    def get_role(self):
        from .models import Booking
        try:
            booking = Booking.objects.select_related(
                'care_request', 'carer__user'
            ).get(pk=self.booking_id)
        except Booking.DoesNotExist:
            return None

        is_participant = (
            booking.care_request.receiver_id == self.user.id
            or booking.carer.user_id == self.user.id
        )
        if not is_participant:
            return None

        # Same gate the web TrackingView enforces before it even renders the
        # map — matters here too since the mobile app connects directly,
        # with no server-rendered gatekeeper page in front of it.
        if booking.status not in ('accepted', 'completed') or not booking.is_paid:
            return None

        return 'patient' if booking.care_request.receiver_id == self.user.id else 'carer'

    @database_sync_to_async
    def save_location(self, lat, lng):
        from .models import Booking
        booking = Booking.objects.get(pk=self.booking_id)
        if self.role == 'carer':
            booking.carer_lat, booking.carer_lng = lat, lng
        else:
            booking.patient_lat, booking.patient_lng = lat, lng
        booking.location_updated_at = timezone.now()
        booking.save(update_fields=[
            'carer_lat', 'carer_lng', 'patient_lat', 'patient_lng', 'location_updated_at'
        ])
