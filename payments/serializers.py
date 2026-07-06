from rest_framework import serializers
from .models import Payment, Transaction


class TransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Transaction
        fields = ['id', 'transaction_type', 'amount', 'status', 'stripe_reference', 'note', 'created_at']


class PaymentSerializer(serializers.ModelSerializer):
    transactions = TransactionSerializer(many=True, read_only=True)
    carer_payout = serializers.ReadOnlyField()
    booking_title = serializers.CharField(source='booking.care_request.title', read_only=True)

    class Meta:
        model = Payment
        fields = [
            'id', 'booking', 'booking_title', 'amount', 'platform_fee', 'carer_payout',
            'currency', 'status', 'stripe_payment_intent_id', 'stripe_client_secret',
            'transactions', 'created_at',
        ]
        read_only_fields = fields
