from rest_framework import serializers
from .models import CarerProfile, CareRequest, Booking, Review, iban_validator
from accounts.serializers import UserSerializer, PublicUserSerializer
from . import rules


class CarerProfileSerializer(serializers.ModelSerializer):
    """Public-facing carer profile - listings and matched-carer views.
    Deliberately omits email/phone and exact coordinates."""
    user = PublicUserSerializer(read_only=True)
    average_rating = serializers.ReadOnlyField()
    total_reviews = serializers.ReadOnlyField()
    category_display = serializers.CharField(source='get_category_display', read_only=True)
    availability_display = serializers.CharField(source='get_availability_status_display', read_only=True)
    is_online = serializers.ReadOnlyField()

    class Meta:
        model = CarerProfile
        fields = [
            'id', 'user', 'category', 'category_display', 'bio',
            'years_of_experience', 'availability_status', 'availability_display', 'is_online',
            'profile_picture', 'location', 'is_verified',
            'average_rating', 'total_reviews', 'created_at'
        ]
        # Everything on the public profile is server-controlled or edited only
        # through the owner's own endpoint.
        read_only_fields = fields

    def create(self, validated_data):
        validated_data['user'] = self.context['request'].user
        return super().create(validated_data)


class MyCarerProfileSerializer(CarerProfileSerializer):
    """The authenticated carer's own profile - includes onboarding/verification
    state they need to see, but never anyone else's documents.
    is_verified / documents_submitted are admin- or server-controlled."""
    has_active_booking = serializers.ReadOnlyField()
    documents_complete = serializers.ReadOnlyField()
    bank_details_complete = serializers.ReadOnlyField()

    class Meta(CarerProfileSerializer.Meta):
        fields = CarerProfileSerializer.Meta.fields + [
            'latitude', 'longitude',
            'cnic_number', 'documents_submitted', 'documents_complete',
            'bank_account_title', 'bank_name', 'iban', 'bank_details_complete',
            'has_active_booking',
        ]
        read_only_fields = [
            'id', 'user', 'is_verified', 'documents_submitted', 'average_rating',
            'total_reviews', 'created_at', 'availability_status', 'cnic_number',
            'bank_account_title', 'bank_name', 'iban',
        ]

    def validate_latitude(self, v):
        if v is not None and not (-90 <= float(v) <= 90):
            raise serializers.ValidationError('Invalid latitude.')
        return v

    def validate_longitude(self, v):
        if v is not None and not (-180 <= float(v) <= 180):
            raise serializers.ValidationError('Invalid longitude.')
        return v


class CarerOnboardingSerializer(serializers.Serializer):
    """Multipart POST for identity + credential + bank-detail submission.
    Mirrors care/views.py's CarerOnboardingView exactly."""
    cnic_number = serializers.CharField(required=False, allow_blank=True)
    full_legal_name = serializers.CharField(required=False, allow_blank=True)
    bank_account_title = serializers.CharField(required=False, allow_blank=True)
    bank_name = serializers.CharField(required=False, allow_blank=True)
    iban = serializers.CharField(required=False, allow_blank=True)
    # FileField (not ImageField) to match the web app's behavior exactly —
    # it stores whatever's uploaded without validating it decodes as an
    # actual image.
    cnic_front = serializers.FileField(required=False)
    cnic_back = serializers.FileField(required=False)
    degree = serializers.FileField(required=False)
    pnc_card = serializers.FileField(required=False)
    work_experience = serializers.FileField(required=False)

    def _doc(self, f):
        from django.core.exceptions import ValidationError as DjErr
        try:
            return rules.validate_document(f)
        except DjErr as e:
            raise serializers.ValidationError(e.messages)

    validate_cnic_front = validate_cnic_back = validate_degree = validate_pnc_card = validate_work_experience = lambda self, f: self._doc(f)

    def validate_iban(self, value):
        value = value.strip().upper().replace(' ', '')
        if value:
            iban_validator(value)
        return value


class ReviewSerializer(serializers.ModelSerializer):
    reviewer_name = serializers.CharField(source='reviewer.name', read_only=True)

    class Meta:
        model = Review
        fields = ['id', 'carer', 'reviewer', 'reviewer_name', 'rating', 'comment', 'created_at']
        read_only_fields = ['carer', 'reviewer', 'created_at']
        extra_kwargs = {'rating': {'min_value': 1, 'max_value': 5}}

    def create(self, validated_data):
        validated_data['reviewer'] = self.context['request'].user
        return super().create(validated_data)


class CareRequestSerializer(serializers.ModelSerializer):
    receiver_name = serializers.CharField(source='receiver.name', read_only=True)
    required_carer_type_display = serializers.CharField(
        source='get_required_carer_type_display', read_only=True
    )
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    matched_carers_count = serializers.SerializerMethodField()
    distance_km = serializers.SerializerMethodField()

    class Meta:
        model = CareRequest
        fields = [
            'id', 'receiver', 'receiver_name', 'title', 'description',
            'required_carer_type', 'required_carer_type_display',
            'location', 'latitude', 'longitude', 'budget', 'status', 'status_display',
            'matched_carers_count', 'distance_km', 'created_at'
        ]
        read_only_fields = ['receiver', 'status', 'created_at']
        extra_kwargs = {
            # Required in practice (enforced in the view, matching the web
            # app's "location access is mandatory" rule) but kept non-required
            # here so the error message can be a friendly one from the view
            # rather than a generic DRF field error.
            'latitude': {'required': False},
            'longitude': {'required': False},
        }

    def validate_budget(self, v):
        if v is not None and (v <= 0 or v > rules.MAX_BID):
            raise serializers.ValidationError('Budget must be a positive amount.')
        return v

    def validate_latitude(self, v):
        if v is not None and not (-90 <= float(v) <= 90):
            raise serializers.ValidationError('Invalid latitude.')
        return v

    def validate_longitude(self, v):
        if v is not None and not (-180 <= float(v) <= 180):
            raise serializers.ValidationError('Invalid longitude.')
        return v

    def get_matched_carers_count(self, obj):
        return obj.get_matched_carers().count()

    def get_distance_km(self, obj):
        request = self.context.get('request')
        if not request or not request.user.is_authenticated or request.user.role != 'carer':
            return None
        try:
            profile = request.user.carer_profile
        except CarerProfile.DoesNotExist:
            return None
        return obj.distance_km_to(profile)

    def create(self, validated_data):
        validated_data['receiver'] = self.context['request'].user
        return super().create(validated_data)


class BookingSerializer(serializers.ModelSerializer):
    carer_name = serializers.CharField(source='carer.user.name', read_only=True)
    carer_category = serializers.CharField(source='carer.get_category_display', read_only=True)
    carer_rating = serializers.FloatField(source='carer.average_rating', read_only=True)
    carer_profile_picture = serializers.ImageField(source='carer.profile_picture', read_only=True)
    request_title = serializers.CharField(source='care_request.title', read_only=True)
    request_location = serializers.CharField(source='care_request.location', read_only=True)
    request_status = serializers.CharField(source='care_request.status', read_only=True)
    receiver_name = serializers.CharField(source='care_request.receiver.name', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    is_paid = serializers.ReadOnlyField()
    distance_km = serializers.SerializerMethodField()

    class Meta:
        model = Booking
        fields = [
            'id', 'care_request', 'request_title', 'request_location', 'request_status',
            'receiver_name', 'carer', 'carer_name',
            'carer_category', 'carer_rating', 'carer_profile_picture',
            'status', 'status_display', 'bid_amount', 'is_paid', 'distance_km',
            'message', 'created_at', 'updated_at'
        ]
        read_only_fields = ['status', 'bid_amount', 'created_at', 'updated_at']

    def get_distance_km(self, obj):
        return obj.care_request.distance_km_to(obj.carer)
