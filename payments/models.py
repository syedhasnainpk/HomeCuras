from decimal import Decimal
from django.db import models
from django.conf import settings

from care.models import Booking


class Payment(models.Model):
    STATUS_CHOICES = [
        ('requires_payment', 'Requires Payment'),
        ('requires_capture', 'Authorized (Requires Capture)'),
        ('processing', 'Processing'),
        ('succeeded', 'Succeeded'),
        ('refunded', 'Refunded'),
        ('failed', 'Failed'),
        ('canceled', 'Canceled'),
    ]

    booking = models.OneToOneField(
        Booking,
        on_delete=models.CASCADE,
        related_name='payment'
    )
    payer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='payments'
    )
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    platform_fee = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    currency = models.CharField(max_length=10, default='usd')
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default='requires_payment')

    # Stripe-specific (used when PAYMENT_PROVIDER == 'stripe' or 'mock')
    stripe_payment_intent_id = models.CharField(max_length=255, blank=True)
    stripe_client_secret = models.CharField(max_length=255, blank=True)

    # Generic — populated for any provider (Safepay's "tracker" token, etc.)
    provider = models.CharField(max_length=20, default='mock')
    provider_reference = models.CharField(max_length=255, blank=True)
    checkout_url = models.URLField(max_length=500, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'Payment #{self.id} — {self.amount} {self.currency} [{self.status}]'

    @property
    def carer_payout(self):
        return self.amount - self.platform_fee

    @property
    def amount_cents(self):
        return int(self.amount * 100)


class Transaction(models.Model):
    TYPE_CHOICES = [
        ('authorization', 'Authorization'),
        ('capture', 'Capture'),
        ('refund', 'Refund'),
        ('fee', 'Platform Fee'),
        ('payout', 'Carer Payout'),
    ]
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('succeeded', 'Succeeded'),
        ('failed', 'Failed'),
    ]

    payment = models.ForeignKey(
        Payment,
        on_delete=models.CASCADE,
        related_name='transactions'
    )
    transaction_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    stripe_reference = models.CharField(max_length=255, blank=True)
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.transaction_type} {self.amount} [{self.status}]'
