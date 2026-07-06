from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.shortcuts import render, redirect, get_object_or_404
from django.views import View
from django.views.generic import ListView
from django.conf import settings

from care.models import Booking
from . import services
from .models import Payment


class CheckoutView(LoginRequiredMixin, View):
    """Checkout page for a booking's payment — UI branches per provider:
    mock shows a one-click 'Authorize' button, Stripe embeds Elements,
    Safepay shows a button linking out to their hosted checkout page."""
    template_name = 'payments/checkout.html'

    def get(self, request, booking_id):
        booking = get_object_or_404(Booking, pk=booking_id)
        if booking.care_request.receiver != request.user:
            messages.error(request, 'Access denied.')
            return redirect('care:receiver_dashboard')

        payment = services.create_payment_for_booking(booking, request.user)
        return render(request, self.template_name, {
            'booking': booking,
            'payment': payment,
            'stripe_pk': settings.STRIPE_PUBLISHABLE_KEY,
            'provider': services.PROVIDER,
            'mock_mode': services.MOCK,
        })


class ConfirmPaymentView(LoginRequiredMixin, View):
    """Marks the payment as authorized after client-side confirmation.

    In MOCK mode this simply flips the status; with real Stripe the webhook
    is the source of truth, but this gives immediate UX feedback.
    """
    def post(self, request, payment_id):
        payment = get_object_or_404(Payment, pk=payment_id, payer=request.user)
        services.mark_authorized(payment)
        messages.success(request, 'Payment transferred — you can now track your carer live until the visit is complete.')
        return redirect('care:track_booking', pk=payment.booking.id)


class SafepayReturnView(LoginRequiredMixin, View):
    """Where Safepay's hosted checkout redirects the browser back to after
    the patient pays (?tracker=... is appended by Safepay)."""
    def get(self, request, payment_id):
        payment = get_object_or_404(Payment, pk=payment_id, payer=request.user)
        tracker = request.GET.get('tracker', payment.provider_reference)

        from . import safepay_client
        try:
            data = safepay_client.fetch_tracker(tracker)
            state = (data.get('data') or {}).get('tracker', {}).get('state', '')
        except safepay_client.SafepayError:
            state = ''

        if state == 'TRACKER_ENDED' or payment.status in ('requires_capture', 'succeeded'):
            services.mark_authorized(payment)
            messages.success(request, 'Payment transferred — you can now track your carer live until the visit is complete.')
            return redirect('care:track_booking', pk=payment.booking.id)

        messages.error(request, "We couldn't confirm your payment yet. If money left your account, it will reconcile shortly — otherwise please try again.")
        return redirect('payments:checkout', booking_id=payment.booking_id)


class SafepayCancelView(LoginRequiredMixin, View):
    def get(self, request, payment_id):
        payment = get_object_or_404(Payment, pk=payment_id, payer=request.user)
        messages.info(request, 'Payment cancelled.')
        return redirect('care:request_detail', pk=payment.booking.care_request_id)


class PaymentHistoryView(LoginRequiredMixin, ListView):
    template_name = 'payments/history.html'
    context_object_name = 'payments'
    paginate_by = 15

    def get_queryset(self):
        user = self.request.user
        if user.role == 'carer':
            return Payment.objects.filter(
                booking__carer__user=user
            ).select_related('booking', 'booking__care_request')
        return Payment.objects.filter(payer=user).select_related('booking', 'booking__care_request')

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        if self.request.user.role == 'carer':
            paid = self.get_queryset().filter(status='succeeded')
            ctx['total_earned'] = sum(p.carer_payout for p in paid)
        return ctx
