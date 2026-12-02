import json

import stripe
from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator
from rest_framework import generics, status
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from care.models import Booking
from .models import Payment
from .serializers import PaymentSerializer
from . import services


class PaymentListAPIView(generics.ListAPIView):
    serializer_class = PaymentSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        if user.role == 'carer':
            return Payment.objects.filter(booking__carer__user=user)
        return Payment.objects.filter(payer=user)


class CreatePaymentIntentAPIView(APIView):
    """POST {booking_id} -> creates Payment + PaymentIntent, returns client_secret."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        booking_id = request.data.get('booking_id')
        try:
            booking = generics.get_object_or_404(Booking, pk=int(booking_id))
        except (TypeError, ValueError):
            return Response({'error': 'booking_id is required.'}, status=400)
        if booking.care_request.receiver != request.user:
            return Response({'error': 'Access denied'}, status=status.HTTP_403_FORBIDDEN)
        if booking.status != 'accepted':
            return Response({'error': 'Payment is only available for an accepted quote.'}, status=400)
        payment = services.create_payment_for_booking(booking, request.user)
        return Response({
            'payment_id': payment.id,
            'client_secret': payment.stripe_client_secret,
            'amount': str(payment.amount),
            'publishable_key': settings.STRIPE_PUBLISHABLE_KEY,
        }, status=status.HTTP_201_CREATED)


class PaymentDetailAPIView(generics.RetrieveAPIView):
    serializer_class = PaymentSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return Payment.objects.filter(payer=self.request.user)


@method_decorator(csrf_exempt, name='dispatch')
class SafepayWebhookView(APIView):
    """Safepay -> server webhook. HMAC-SHA512 signed via X-SFPY-SIGNATURE."""
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        from . import safepay_client

        signature = request.META.get('HTTP_X_SFPY_SIGNATURE', '')
        # Fail closed: an unconfigured secret means anyone could forge "paid".
        if not settings.SAFEPAY_WEBHOOK_SECRET or not safepay_client.verify_webhook_signature(
            request.body, signature, settings.SAFEPAY_WEBHOOK_SECRET
        ):
            return HttpResponse(status=400)

        try:
            event = json.loads(request.body)
            event_type = event.get('type', '')
            data = event.get('data') or {}
            if not isinstance(data, dict):
                raise ValueError
        except (ValueError, AttributeError):
            return HttpResponse(status=400)
        tracker = data.get('tracker')
        payment = Payment.objects.filter(provider_reference=tracker).first() if tracker else None

        if payment:
            if event_type in ('payment.succeeded', 'authorization.succeeded'):
                services.mark_authorized(payment)
            elif event_type == 'payment.failed':
                payment.status = 'failed'
                payment.save(update_fields=['status'])
            elif event_type in ('payment.refunded', 'void.succeeded'):
                payment.status = 'refunded'
                payment.save(update_fields=['status'])

        return HttpResponse(status=200)


@method_decorator(csrf_exempt, name='dispatch')
class StripeWebhookView(APIView):
    """Stripe -> server webhook. Source of truth for payment status."""
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        payload = request.body
        sig_header = request.META.get('HTTP_STRIPE_SIGNATURE', '')
        endpoint_secret = settings.STRIPE_WEBHOOK_SECRET

        if not endpoint_secret:
            return HttpResponse(status=400)  # fail closed
        try:
            event = stripe.Webhook.construct_event(payload, sig_header, endpoint_secret)
            event_type = event['type']
            obj = event['data']['object']
        except (ValueError, KeyError, TypeError, stripe.error.SignatureVerificationError):
            return HttpResponse(status=400)
        intent_id = obj.get('id')
        payment = Payment.objects.filter(stripe_payment_intent_id=intent_id).first()

        if payment:
            if event_type == 'payment_intent.amount_capturable_updated':
                services.mark_authorized(payment)
            elif event_type == 'payment_intent.succeeded':
                payment.status = 'succeeded'
                payment.save(update_fields=['status'])
            elif event_type == 'payment_intent.payment_failed':
                payment.status = 'failed'
                payment.save(update_fields=['status'])

        return HttpResponse(status=200)
