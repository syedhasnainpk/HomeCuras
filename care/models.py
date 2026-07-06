from math import radians, sin, cos, sqrt, atan2

from django.db import models
from django.conf import settings
from django.core.validators import MinValueValidator, MaxValueValidator, RegexValidator

iban_validator = RegexValidator(
    regex=r'^[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}$',
    message='Enter a valid IBAN (e.g. PK36SCBL0000001123456702).',
)


def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance between two lat/lng points, in kilometres."""
    r = 6371.0
    lat1, lon1, lat2, lon2 = map(radians, [lat1, lon1, lat2, lon2])
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    return r * 2 * atan2(sqrt(a), sqrt(1 - a))


class CarerProfile(models.Model):
    CATEGORY_CHOICES = [
        ('nurse', 'Nurse'),
        ('physiotherapist', 'Physiotherapist'),
        ('caregiver', 'General Caregiver'),
        ('doctor', 'Doctor'),
        ('occupational_therapist', 'Occupational Therapist'),
        ('mental_health', 'Mental Health Professional'),
        ('home_aide', 'Home Health Aide'),
        ('nutritionist', 'Nutritionist'),
    ]

    # inDrive-style: a provider is not on a fixed schedule — they go online
    # to work whenever they want, and only online providers get matched.
    AVAILABILITY_CHOICES = [
        ('online', 'Online — ready to work'),
        ('offline', 'Offline'),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='carer_profile'
    )
    category = models.CharField(max_length=50, choices=CATEGORY_CHOICES)
    bio = models.TextField(blank=True)
    years_of_experience = models.PositiveIntegerField(default=0)
    availability_status = models.CharField(
        max_length=20,
        choices=AVAILABILITY_CHOICES,
        default='offline'
    )
    profile_picture = models.ImageField(
        upload_to='profile_pictures/',
        blank=True,
        null=True
    )
    location = models.CharField(max_length=200, blank=True)
    # Captured from the browser whenever the carer goes online — used to
    # show patients how far away (in km) each quote is coming from.
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)

    # Verification documents (required to be verified before matching)
    cnic_number = models.CharField(max_length=20, blank=True)
    cnic_front = models.ImageField(upload_to='documents/cnic/', blank=True, null=True)
    cnic_back = models.ImageField(upload_to='documents/cnic/', blank=True, null=True)
    degree = models.FileField(upload_to='documents/degree/', blank=True, null=True)
    pnc_card = models.FileField(upload_to='documents/pnc/', blank=True, null=True)
    work_experience = models.FileField(upload_to='documents/experience/', blank=True, null=True)

    # Bank details — required for verification so payouts can be sent here.
    bank_account_title = models.CharField(max_length=150, blank=True)
    bank_name = models.CharField(max_length=100, blank=True)
    iban = models.CharField(max_length=34, blank=True, validators=[iban_validator])

    is_verified = models.BooleanField(default=False)
    documents_submitted = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'{self.user.name} — {self.get_category_display()}'

    @property
    def is_online(self):
        return self.availability_status == 'online'

    @property
    def has_active_booking(self):
        """True while the carer has a job that's been accepted but not yet
        completed/cancelled — they shouldn't see or take on new requests
        until this one wraps up."""
        return self.bookings.filter(status='accepted').exists()

    @property
    def documents_complete(self):
        return all([self.cnic_front, self.cnic_back, self.degree, self.pnc_card])

    @property
    def bank_details_complete(self):
        return bool(self.bank_account_title and self.iban)

    @property
    def average_rating(self):
        reviews = self.reviews.all()
        if not reviews.exists():
            return 0.0
        return round(sum(r.rating for r in reviews) / reviews.count(), 1)

    @property
    def total_reviews(self):
        return self.reviews.count()

    class Meta:
        ordering = ['-created_at']


class CareRequest(models.Model):
    STATUS_CHOICES = [
        ('open', 'Open'),
        ('in_progress', 'In Progress'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
    ]

    CARER_TYPE_CHOICES = CarerProfile.CATEGORY_CHOICES

    receiver = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='care_requests'
    )
    title = models.CharField(max_length=200)
    description = models.TextField()
    required_carer_type = models.CharField(max_length=50, choices=CARER_TYPE_CHOICES)
    location = models.CharField(max_length=200)
    # Captured from the browser when the request is posted — used to show
    # each carer (and the patient) the distance in km between them.
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    budget = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='open')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'{self.title} by {self.receiver.name}'

    @classmethod
    def get_active_for(cls, user):
        """A receiver's in-flight request (not yet completed/cancelled), if
        any — used to stop them from posting a second one at the same time."""
        return cls.objects.filter(receiver=user, status__in=['open', 'in_progress']).first()

    def distance_km_to(self, carer_profile):
        """Distance in km to a carer, or None if either side lacks coordinates."""
        if None in (self.latitude, self.longitude, carer_profile.latitude, carer_profile.longitude):
            return None
        return round(haversine_km(self.latitude, self.longitude, carer_profile.latitude, carer_profile.longitude), 1)

    def get_matched_carers(self):
        # Only verified providers who are online AND not already tied up
        # with another accepted job get matched.
        return CarerProfile.objects.filter(
            category=self.required_carer_type,
            availability_status='online',
            is_verified=True,
        ).exclude(
            bookings__status='accepted'
        ).select_related('user')

    class Meta:
        ordering = ['-created_at']


class Booking(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('accepted', 'Accepted'),
        ('rejected', 'Rejected'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
    ]

    care_request = models.ForeignKey(
        CareRequest,
        on_delete=models.CASCADE,
        related_name='bookings'
    )
    carer = models.ForeignKey(
        CarerProfile,
        on_delete=models.CASCADE,
        related_name='bookings'
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    # The price the carer quotes for THIS request (inDrive-style bidding).
    bid_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    message = models.TextField(blank=True)

    # Live location — populated once payment is transferred, so both sides
    # can see each other on the map until the carer arrives.
    carer_lat = models.FloatField(null=True, blank=True)
    carer_lng = models.FloatField(null=True, blank=True)
    patient_lat = models.FloatField(null=True, blank=True)
    patient_lng = models.FloatField(null=True, blank=True)
    location_updated_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'Booking: {self.care_request.title} → {self.carer.user.name} [{self.status}]'

    @property
    def is_paid(self):
        payment = getattr(self, 'payment', None)
        return bool(payment and payment.status in ('requires_capture', 'succeeded'))

    class Meta:
        ordering = ['-created_at']
        unique_together = ['care_request', 'carer']


class Review(models.Model):
    carer = models.ForeignKey(
        CarerProfile,
        on_delete=models.CASCADE,
        related_name='reviews'
    )
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='given_reviews'
    )
    booking = models.OneToOneField(
        Booking,
        on_delete=models.CASCADE,
        related_name='review',
        null=True,
        blank=True
    )
    rating = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'{self.reviewer.name} rated {self.carer.user.name}: {self.rating}/5'

    class Meta:
        ordering = ['-created_at']
        unique_together = ['carer', 'reviewer']
