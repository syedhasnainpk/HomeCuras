"""
Payment orchestration, provider-agnostic. Three providers are supported via
settings.PAYMENT_PROVIDER:

  'mock'    — default. No keys needed; simulates the whole flow so the app
              is fully runnable out of the box.
  'stripe'  — manual-capture PaymentIntents: authorize on quote-accept,
              capture on booking completion.
  'safepay' — Pakistani gateway (getsafepay.com). Express Checkout captures
              the full amount immediately (no merchant-controlled hold), so
              the 85%/15% escrow is enforced at the *application* level:
              the payout ledger row (and any real disbursement to the
              carer's IBAN) is only written once the booking is completed,
              even though Safepay itself was paid right away.

Whichever provider is active, the external, callable surface is the same:
create_payment_for_booking / mark_authorized / capture_payment / refund_payment.
"""
import uuid
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings

from .models import Payment, Transaction

PROVIDER = settings.PAYMENT_PROVIDER
MOCK = PROVIDER == 'mock'

if PROVIDER == 'stripe':
    import stripe
    stripe.api_key = settings.STRIPE_SECRET_KEY

if PROVIDER == 'safepay':
    from . import safepay_client


def _compute_amount(booking):
    """Amount = the carer's accepted quote (bid), falling back to budget."""
    amount = booking.bid_amount or booking.care_request.budget or 0
    return Decimal(amount or 0).quantize(Decimal('0.01'))


def _platform_fee(amount):
    pct = Decimal(settings.PLATFORM_FEE_PERCENT) / Decimal(100)
    return (amount * pct).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def create_payment_for_booking(booking, payer):
    """Create (or return existing) Payment, and kick off the provider's
    checkout so the patient can pay."""
    existing = Payment.objects.filter(booking=booking).first()
    if existing:
        return existing

    amount = _compute_amount(booking)
    fee = _platform_fee(amount)

    payment = Payment.objects.create(
        booking=booking,
        payer=payer,
        amount=amount,
        platform_fee=fee,
        currency=settings.CURRENCY,
        status='requires_payment',
        provider=PROVIDER,
    )

    if PROVIDER == 'safepay':
        _create_safepay_checkout(payment)
    elif PROVIDER == 'stripe':
        _create_stripe_intent(payment)
    else:
        payment.stripe_payment_intent_id = f'pi_mock_{uuid.uuid4().hex[:16]}'
        payment.stripe_client_secret = f'{payment.stripe_payment_intent_id}_secret_mock'
        payment.save(update_fields=['stripe_payment_intent_id', 'stripe_client_secret'])

    Transaction.objects.create(
        payment=payment,
        transaction_type='authorization',
        amount=amount,
        status='pending',
        stripe_reference=payment.provider_reference or payment.stripe_payment_intent_id,
        note='Payment session created',
    )
    return payment


def _create_stripe_intent(payment):
    import stripe
    intent = stripe.PaymentIntent.create(
        amount=payment.amount_cents,
        currency=payment.currency,
        capture_method='manual',
        metadata={
            'payment_id': payment.id,
            'booking_id': payment.booking_id,
            'platform_fee': str(payment.platform_fee),
        },
    )
    payment.stripe_payment_intent_id = intent.id
    payment.stripe_client_secret = intent.client_secret
    payment.save(update_fields=['stripe_payment_intent_id', 'stripe_client_secret'])


def _create_safepay_checkout(payment):
    tracker = safepay_client.create_session(
        amount_minor=payment.amount_cents,
        currency=payment.currency.upper(),
        order_id=payment.id,
        metadata={'booking_id': payment.booking_id},
    )
    tbt = safepay_client.create_auth_token()
    redirect_url = f'{settings.SITE_URL}/payments/safepay/return/{payment.id}/'
    cancel_url = f'{settings.SITE_URL}/payments/safepay/cancel/{payment.id}/'
    checkout_url = safepay_client.build_checkout_url(tracker, tbt, redirect_url, cancel_url)

    payment.provider_reference = tracker
    payment.checkout_url = checkout_url
    payment.save(update_fields=['provider_reference', 'checkout_url'])


def mark_authorized(payment):
    """Called once the patient has paid — via Stripe's client confirmation,
    Safepay's return-URL / webhook, or the mock 'Authorize' button."""
    if payment.status in ('requires_capture', 'succeeded'):
        return payment
    payment.status = 'requires_capture'
    payment.save(update_fields=['status'])
    payment.transactions.filter(transaction_type='authorization').update(status='succeeded')
    return payment


def provider_confirms_authorized(payment):
    """Ask the real provider whether this payment is actually authorized."""
    try:
        if PROVIDER == 'stripe':
            import stripe
            intent = stripe.PaymentIntent.retrieve(payment.stripe_payment_intent_id)
            return intent.status in ('requires_capture', 'succeeded')
        if PROVIDER == 'safepay':
            data = safepay_client.fetch_tracker(payment.provider_reference)
            return (data.get('data') or {}).get('tracker', {}).get('state', '') == 'TRACKER_ENDED'
    except Exception:
        return False
    return False


def capture_payment(payment):
    """Release the funds — only after the booking is completed.

    For Stripe this actually captures the held authorization. For Safepay
    (and mock) the money was already fully captured at checkout time, so
    this purely writes the internal ledger rows that say 85% is now owed
    to the carer (disbursed to their IBAN outside of this app, e.g. via a
    manual bank transfer or a batch payout process)."""
    if payment.status == 'succeeded':
        return payment

    if PROVIDER == 'stripe':
        import stripe
        intent = stripe.PaymentIntent.capture(payment.stripe_payment_intent_id)
        payment.status = 'succeeded' if intent.status == 'succeeded' else payment.status
    else:
        payment.status = 'succeeded'
    payment.save(update_fields=['status'])

    Transaction.objects.create(
        payment=payment, transaction_type='capture', amount=payment.amount,
        status='succeeded', stripe_reference=payment.provider_reference or payment.stripe_payment_intent_id,
        note='Funds captured on completion' if PROVIDER == 'stripe' else 'Booking completed — payout now owed',
    )
    Transaction.objects.create(
        payment=payment, transaction_type='fee', amount=payment.platform_fee,
        status='succeeded', note=f'{settings.PLATFORM_FEE_PERCENT}% platform fee',
    )
    Transaction.objects.create(
        payment=payment, transaction_type='payout', amount=payment.carer_payout,
        status='succeeded', note='Carer payout — disburse to their registered IBAN',
    )
    return payment


def refund_payment(payment):
    if PROVIDER == 'safepay' and payment.provider_reference:
        if payment.status == 'succeeded':
            safepay_client.refund_tracker(payment.provider_reference, amount_minor=payment.amount_cents)
        else:
            safepay_client.void_tracker(payment.provider_reference)
    elif PROVIDER == 'stripe':
        import stripe
        if payment.status == 'succeeded':
            stripe.Refund.create(payment_intent=payment.stripe_payment_intent_id)
        else:
            stripe.PaymentIntent.cancel(payment.stripe_payment_intent_id)

    payment.status = 'refunded'
    payment.save(update_fields=['status'])
    Transaction.objects.create(
        payment=payment, transaction_type='refund', amount=payment.amount,
        status='succeeded', stripe_reference=payment.provider_reference or payment.stripe_payment_intent_id,
        note='Payment refunded',
    )
    return payment
