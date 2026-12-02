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

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get('request')
        # Gateway secrets belong to the payer only - never the carer.
        if not request or request.user.id != instance.payer_id:
            data.pop('stripe_client_secret', None)
            data.pop('stripe_payment_intent_id', None)
            for t in data.get('transactions', []):
                t.pop('stripe_reference', None)
        return data
