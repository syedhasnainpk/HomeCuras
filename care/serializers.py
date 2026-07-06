from rest_framework import serializers
from .models import CarerProfile, CareRequest, Booking, Review
from accounts.serializers import UserSerializer


class CarerProfileSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)
    average_rating = serializers.ReadOnlyField()
    total_reviews = serializers.ReadOnlyField()
    category_display = serializers.CharField(source='get_category_display', read_only=True)
    availability_display = serializers.CharField(source='get_availability_status_display', read_only=True)

    class Meta:
        model = CarerProfile
        fields = [
            'id', 'user', 'category', 'category_display', 'bio',
            'years_of_experience', 'availability_status', 'availability_display',
            'profile_picture', 'location',
            'average_rating', 'total_reviews', 'created_at'
        ]

    def create(self, validated_data):
        validated_data['user'] = self.context['request'].user
        return super().create(validated_data)


class ReviewSerializer(serializers.ModelSerializer):
    reviewer_name = serializers.CharField(source='reviewer.name', read_only=True)

    class Meta:
        model = Review
        fields = ['id', 'carer', 'reviewer', 'reviewer_name', 'rating', 'comment', 'created_at']
        read_only_fields = ['reviewer', 'created_at']

    def create(self, validated_data):
        validated_data['reviewer'] = self.context['request'].user
        return super().create(validated_data)


class CareRequestSerializer(serializers.ModelSerializer):
    receiver_name = serializers.CharField(source='receiver.name', read_only=True)
    required_carer_type_display = serializers.CharField(
        source='get_required_carer_type_display', read_only=True
    )
    matched_carers_count = serializers.SerializerMethodField()

    class Meta:
        model = CareRequest
        fields = [
            'id', 'receiver', 'receiver_name', 'title', 'description',
            'required_carer_type', 'required_carer_type_display',
            'location', 'budget', 'status', 'matched_carers_count', 'created_at'
        ]
        read_only_fields = ['receiver', 'status', 'created_at']

    def get_matched_carers_count(self, obj):
        return obj.get_matched_carers().count()

    def create(self, validated_data):
        validated_data['receiver'] = self.context['request'].user
        return super().create(validated_data)


class BookingSerializer(serializers.ModelSerializer):
    carer_name = serializers.CharField(source='carer.user.name', read_only=True)
    request_title = serializers.CharField(source='care_request.title', read_only=True)

    class Meta:
        model = Booking
        fields = [
            'id', 'care_request', 'request_title', 'carer', 'carer_name',
            'status', 'message', 'created_at', 'updated_at'
        ]
        read_only_fields = ['status', 'created_at', 'updated_at']
