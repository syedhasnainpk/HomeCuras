from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.parsers import MultiPartParser, FormParser
from django.db.models import Q
from django.shortcuts import get_object_or_404

from . import rules
from .models import CarerProfile, CareRequest, Booking, Review
from .serializers import (
    CarerProfileSerializer, MyCarerProfileSerializer, CarerOnboardingSerializer,
    CareRequestSerializer, BookingSerializer, ReviewSerializer,
)


class CarerProfileListView(generics.ListAPIView):
    serializer_class = CarerProfileSerializer
    permission_classes = [AllowAny]

    def get_queryset(self):
        qs = CarerProfile.objects.select_related('user').prefetch_related('reviews')
        category = self.request.query_params.get('category')
        availability = self.request.query_params.get('availability')
        search = self.request.query_params.get('search')

        if category:
            qs = qs.filter(category=category)
        if availability:
            qs = qs.filter(availability_status=availability)
        if search:
            qs = qs.filter(
                Q(user__name__icontains=search) |
                Q(bio__icontains=search) |
                Q(location__icontains=search)
            )
        return qs


class CarerProfileDetailAPIView(generics.RetrieveAPIView):
    """Public, read-only. Owners edit their profile via /carers/me/."""
    serializer_class = CarerProfileSerializer
    permission_classes = [AllowAny]
    queryset = CarerProfile.objects.select_related('user')


class MyCarerProfileView(generics.RetrieveUpdateAPIView):
    """GET/PATCH the authenticated carer's own profile — includes
    verification/onboarding state not shown on public profiles."""
    serializer_class = MyCarerProfileSerializer
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def get_object(self):
        profile, _ = CarerProfile.objects.get_or_create(user=self.request.user)
        return profile


class CarerOnboardingAPIView(APIView):
    """POST (multipart) identity + credentials + bank details. Mirrors
    care/views.py's CarerOnboardingView — the one place a carer becomes
    eligible for admin verification."""
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        if request.user.role != 'carer':
            return Response({'error': 'Only carers can submit onboarding.'}, status=status.HTTP_403_FORBIDDEN)

        profile, _ = CarerProfile.objects.get_or_create(user=request.user)
        serializer = CarerOnboardingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if data.get('cnic_number'):
            profile.cnic_number = data['cnic_number'].strip()
        if data.get('full_legal_name'):
            request.user.name = data['full_legal_name'].strip()
            request.user.save(update_fields=['name'])

        profile.bank_account_title = data.get('bank_account_title', profile.bank_account_title).strip()
        profile.bank_name = data.get('bank_name', profile.bank_name).strip()
        if 'iban' in data:
            profile.iban = data['iban']

        for field in ('cnic_front', 'cnic_back', 'degree', 'pnc_card', 'work_experience'):
            if data.get(field):
                setattr(profile, field, data[field])

        required = [profile.cnic_front, profile.cnic_back, profile.degree, profile.pnc_card]
        if all(required) and profile.bank_details_complete:
            profile.documents_submitted = True

        profile.save()
        return Response(MyCarerProfileSerializer(profile, context={'request': request}).data)


class UpdateAvailabilityAPIView(APIView):
    """POST {availability_status, latitude?, longitude?}. Going online
    requires a current location (same rule as the web app); going offline
    never does."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if request.user.role != 'carer':
            return Response({'error': 'Only carers have availability.'}, status=status.HTTP_403_FORBIDDEN)

        profile, _ = CarerProfile.objects.get_or_create(user=request.user)
        new_status = request.data.get('availability_status')
        if new_status not in ('online', 'offline'):
            return Response({'error': 'availability_status must be online or offline.'}, status=400)

        if new_status == 'online':
            try:
                lat, lng = rules.parse_coords(request.data.get('latitude'), request.data.get('longitude'))
            except rules.RuleError as e:
                return Response({'error': e.message}, status=400)
            profile.latitude = lat
            profile.longitude = lng

        profile.availability_status = new_status
        profile.save()
        return Response(MyCarerProfileSerializer(profile, context={'request': request}).data)


class CareRequestListCreateView(generics.ListCreateAPIView):
    serializer_class = CareRequestSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        if user.role == 'receiver':
            return CareRequest.objects.filter(receiver=user)
        elif user.role == 'carer':
            try:
                profile = user.carer_profile
            except CarerProfile.DoesNotExist:
                return CareRequest.objects.none()
            if profile.has_active_booking or not profile.is_verified:
                return CareRequest.objects.none()
            return CareRequest.objects.filter(
                required_carer_type=profile.category,
                status='open'
            )
        return CareRequest.objects.none()

    def create(self, request, *args, **kwargs):
        if request.user.role != 'receiver':
            return Response({'error': 'Only care receivers can post requests.'}, status=403)

        active = CareRequest.get_active_for(request.user)
        if active:
            return Response(
                {'error': 'You already have an active care request — complete or cancel it first.',
                 'active_request_id': active.id},
                status=400,
            )

        try:
            rules.parse_coords(request.data.get('latitude'), request.data.get('longitude'))
        except rules.RuleError:
            return Response(
                {'error': 'A valid location is required to post a request - enable location permission and try again.'},
                status=400,
            )

        return super().create(request, *args, **kwargs)


class CareRequestDetailAPIView(generics.RetrieveAPIView):
    """A receiver sees only their own request. A carer sees a request only if
    they are verified and it is open for their category, or they already quoted."""
    serializer_class = CareRequestSerializer
    permission_classes = [IsAuthenticated]
    queryset = CareRequest.objects.all()

    def get_object(self):
        obj = get_object_or_404(CareRequest, pk=self.kwargs['pk'])
        user = self.request.user
        if obj.receiver_id == user.id:
            return obj
        if user.role == 'carer' and rules.carer_can_view_request(getattr(user, 'carer_profile', None), obj):
            return obj
        self.permission_denied(self.request, message='Access denied.')


class CancelCareRequestAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        care_request = get_object_or_404(CareRequest, pk=pk, receiver=request.user)
        if care_request.status != 'open':
            return Response({'error': 'This request can no longer be cancelled — a carer is already booked.'}, status=400)

        care_request.status = 'cancelled'
        care_request.save(update_fields=['status'])
        Booking.objects.filter(care_request=care_request, status='pending').update(status='cancelled')
        return Response({'status': 'cancelled'})


class MatchedCarersView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        care_request = get_object_or_404(CareRequest, pk=pk, receiver=request.user)
        carers = care_request.get_matched_carers()
        carers_sorted = sorted(carers, key=lambda c: c.average_rating, reverse=True)
        serializer = CarerProfileSerializer(carers_sorted, many=True, context={'request': request})
        return Response(serializer.data)


class SubmitBidAPIView(APIView):
    """POST {bid_amount} -> a carer quotes their price on a request
    (inDrive-style). Mirrors care/views.py's SubmitBidView."""
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if request.user.role != 'carer':
            return Response({'error': 'Only carers can send quotes.'}, status=403)

        care_request = get_object_or_404(CareRequest, pk=pk)
        profile = getattr(request.user, 'carer_profile', None)
        try:
            booking, created = rules.place_bid(profile, care_request, request.data.get('bid_amount', ''))
        except rules.RuleError as e:
            return Response({'error': e.message}, status=e.status)

        return Response(
            BookingSerializer(booking, context={'request': request}).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class BookingListCreateView(generics.ListAPIView):
    """Listing only — a carer's quote is created via SubmitBidAPIView, not
    by posting a Booking directly, so this is read-only."""
    serializer_class = BookingSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        if user.role == 'receiver':
            return Booking.objects.filter(care_request__receiver=user).select_related(
                'carer', 'carer__user', 'care_request'
            )
        elif user.role == 'carer':
            try:
                return Booking.objects.filter(carer=user.carer_profile).select_related(
                    'carer', 'carer__user', 'care_request'
                )
            except CarerProfile.DoesNotExist:
                return Booking.objects.none()
        return Booking.objects.none()


class BookingUpdateView(generics.UpdateAPIView):
    """Status transitions, matching care/views.py's UpdateBookingStatusView
    exactly: a carer may only withdraw (cancel) their own pending quote; a
    receiver accepts/rejects a pending quote or completes an accepted one."""
    serializer_class = BookingSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        if user.role == 'carer':
            try:
                return Booking.objects.filter(carer=user.carer_profile)
            except CarerProfile.DoesNotExist:
                return Booking.objects.none()
        return Booking.objects.filter(care_request__receiver=user)

    def partial_update(self, request, *args, **kwargs):
        booking = self.get_object()
        try:
            rules.transition_booking(request.user, booking, request.data.get('status'))
        except rules.RuleError as e:
            return Response({'error': e.message}, status=e.status)
        booking.refresh_from_db()

        return Response(BookingSerializer(booking, context={'request': request}).data)

    def put(self, request, *args, **kwargs):
        return self.partial_update(request, *args, **kwargs)


class ReviewListCreateView(generics.ListCreateAPIView):
    serializer_class = ReviewSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        carer_pk = self.kwargs.get('carer_pk')
        return Review.objects.filter(carer_id=carer_pk).select_related('reviewer')

    def perform_create(self, serializer):
        from rest_framework.exceptions import PermissionDenied, ValidationError
        carer = get_object_or_404(CarerProfile, pk=self.kwargs['carer_pk'])
        try:
            rules.check_can_review(self.request.user, carer)
        except rules.RuleError as e:
            if e.status == 403:
                raise PermissionDenied(e.message)
            raise ValidationError({'error': e.message})
        serializer.save(reviewer=self.request.user, carer=carer)
