"""
Business rules shared by the web views AND the REST API, so the two can never
drift apart (they did before: the API had checks the web forms lacked).
"""
import math
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile

from .models import Booking, CarerProfile, CareRequest, Review

MAX_DOC_BYTES = 5 * 1024 * 1024
MAX_BID = Decimal('9999999.99')


class RuleError(Exception):
    """A business-rule violation with a message safe to show to the user."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


# ------------------------------------------------------------- coordinates
def parse_coords(lat, lng):
    """Return (lat, lng) as finite floats within range, or raise RuleError."""
    try:
        lat_f, lng_f = float(lat), float(lng)
    except (TypeError, ValueError):
        raise RuleError('A valid location is required.')
    if not (math.isfinite(lat_f) and math.isfinite(lng_f)) or not (-90 <= lat_f <= 90) or not (-180 <= lng_f <= 180):
        raise RuleError('That location is not valid.')
    return lat_f, lng_f


def safe_coords(lat, lng):
    """Like parse_coords but returns None instead of raising (for sockets)."""
    try:
        return parse_coords(lat, lng)
    except RuleError:
        return None


# ------------------------------------------------------------------ money
def parse_money(value, *, allow_blank=False):
    if value in (None, '') and allow_blank:
        return None
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise RuleError('Enter a valid amount.')
    if not amount.is_finite() or amount > MAX_BID:
        raise RuleError('Enter a valid amount.')
    amount = amount.quantize(Decimal('0.01'))
    if amount < Decimal('0.01'):
        raise RuleError('Enter a valid amount.')
    return amount


# ------------------------------------------------------------------- bids
def can_view_requests(profile):
    """Only verified carers may see patients' addresses and details."""
    return bool(profile and profile.is_verified)


def carer_can_view_request(profile, care_request):
    if not profile:
        return False
    if Booking.objects.filter(care_request=care_request, carer=profile).exists():
        return True
    return (profile.is_verified and care_request.status == 'open'
            and care_request.required_carer_type == profile.category)


def place_bid(profile, care_request, raw_amount):
    """Create or update a carer's pending quote. Returns (booking, created)."""
    if not profile:
        raise RuleError('Complete your provider profile first.')
    if not profile.is_verified:
        raise RuleError('Your account must be verified before you can send quotes.', 403)
    if profile.has_active_booking:
        raise RuleError('You have an active booking - complete it before quoting on new requests.')
    if care_request.status != 'open':
        raise RuleError('This request is no longer open for quotes.')
    if care_request.required_carer_type != profile.category:
        raise RuleError('This request is for a different type of carer.', 403)

    amount = parse_money(raw_amount)

    booking = Booking.objects.filter(care_request=care_request, carer=profile).first()
    if booking is None:
        return Booking.objects.create(care_request=care_request, carer=profile, bid_amount=amount, status='pending'), True
    if booking.status != 'pending':
        raise RuleError(f'Your quote can no longer be changed (it is {booking.get_status_display().lower()}).')
    booking.bid_amount = amount
    booking.save(update_fields=['bid_amount', 'updated_at'])
    return booking, False


# --------------------------------------------------------------- bookings
def transition_booking(user, booking, new_status):
    """Apply a status change on behalf of `user` or raise RuleError."""
    cur = booking.status
    request_obj = booking.care_request

    if user.role == 'carer':
        profile = getattr(user, 'carer_profile', None)
        if not profile or booking.carer_id != profile.id:
            raise RuleError('Not found.', 404)
        if new_status == 'cancelled' and cur in ('pending', 'accepted'):
            _cancel(booking, by_carer=True)
            return booking
        raise RuleError(f'Cannot change a {cur} booking to {new_status}.')

    if user.role == 'receiver':
        if request_obj.receiver_id != user.id:
            raise RuleError('Not found.', 404)

        if cur == 'pending' and new_status == 'rejected':
            booking.status = 'rejected'
            booking.save()
            return booking

        if cur == 'pending' and new_status == 'accepted':
            if request_obj.status != 'open':
                raise RuleError('This request is no longer open.')
            if Booking.objects.filter(care_request=request_obj, status='accepted').exists():
                raise RuleError('You have already accepted a quote for this request.')
            if Booking.objects.filter(carer=booking.carer, status='accepted').exists():
                raise RuleError('This carer was just booked by someone else. Please choose another quote.')
            booking.status = 'accepted'
            booking.save()
            request_obj.status = 'in_progress'
            request_obj.save(update_fields=['status', 'updated_at'])
            # The other quotes lost - close them so they don't linger as "pending".
            for other in Booking.objects.filter(care_request=request_obj, status='pending').exclude(pk=booking.pk):
                other.status = 'rejected'
                other.save()
            return booking

        if cur == 'accepted' and new_status == 'completed':
            if not booking.is_paid:
                raise RuleError('Payment has not been made for this booking yet.')
            booking.status = 'completed'
            booking.save()
            request_obj.status = 'completed'
            request_obj.save(update_fields=['status', 'updated_at'])
            return booking

        if cur in ('pending', 'accepted') and new_status == 'cancelled':
            if cur == 'pending':
                raise RuleError('Decline the quote instead.')
            _cancel(booking, by_carer=False)
            return booking

    raise RuleError(f'Cannot change a {cur} booking to {new_status}.')


def _cancel(booking, by_carer):
    was_accepted = booking.status == 'accepted'
    booking.status = 'cancelled'
    booking.save()  # signal refunds an unreleased payment
    if was_accepted:
        req = booking.care_request
        # If the carer backs out the patient gets their request back, open for new quotes.
        req.status = 'open' if by_carer else 'cancelled'
        req.save(update_fields=['status', 'updated_at'])


# --------------------------------------------------------------- payments
def booking_payable(booking):
    return booking.status == 'accepted'


# ---------------------------------------------------------------- reviews
def can_review(user, carer_profile):
    return (user.is_authenticated and user.role == 'receiver' and Booking.objects.filter(
        care_request__receiver=user, carer=carer_profile, status='completed').exists())


def check_can_review(user, carer_profile):
    if not can_review(user, carer_profile):
        raise RuleError('You can only review a carer after a completed visit.', 403)
    if Review.objects.filter(carer=carer_profile, reviewer=user).exists():
        raise RuleError('You have already reviewed this carer.')


# ---------------------------------------------------------------- uploads
_ALLOWED = {'.jpg': (b'\xff\xd8\xff',), '.jpeg': (b'\xff\xd8\xff',), '.png': (b'\x89PNG\r\n\x1a\n',),
            '.pdf': (b'%PDF',), '.webp': (b'RIFF',)}


def validate_document(f):
    """Credential uploads: jpg/png/webp/pdf only, <= 5 MB, content must match the extension."""
    if not isinstance(f, UploadedFile):
        return f
    name = (f.name or '').lower()
    ext = name[name.rfind('.'):] if '.' in name else ''
    if ext not in _ALLOWED:
        raise ValidationError('Upload a JPG, PNG, WebP or PDF file.')
    if f.size > MAX_DOC_BYTES:
        raise ValidationError('File is too large (max 5 MB).')
    head = f.read(12)
    f.seek(0)
    if not any(head.startswith(sig) for sig in _ALLOWED[ext]):
        raise ValidationError('That file does not look like a valid ' + ext.lstrip('.').upper() + '.')
    return f
