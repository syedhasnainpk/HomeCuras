from rest_framework import generics, status, filters
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated, AllowAny
from django.db.models import Q
from .models import CarerProfile, CareRequest, Booking, Review
from .serializers import (
    CarerProfileSerializer, CareRequestSerializer,
    BookingSerializer, ReviewSerializer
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


class CarerProfileDetailAPIView(generics.RetrieveUpdateAPIView):
    serializer_class = CarerProfileSerializer
    permission_classes = [IsAuthenticated]
    queryset = CarerProfile.objects.select_related('user')

    def get_permissions(self):
        if self.request.method == 'GET':
            return [AllowAny()]
        return [IsAuthenticated()]


class MyCarerProfileView(generics.RetrieveUpdateAPIView):
    serializer_class = CarerProfileSerializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        profile, _ = CarerProfile.objects.get_or_create(user=self.request.user)
        return profile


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
                return CareRequest.objects.filter(
                    required_carer_type=profile.category,
                    status='open'
                )
            except CarerProfile.DoesNotExist:
                return CareRequest.objects.none()
        return CareRequest.objects.none()


class CareRequestDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = CareRequestSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return CareRequest.objects.filter(receiver=self.request.user)


class MatchedCarersView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        care_request = CareRequest.objects.get(pk=pk, receiver=request.user)
        carers = care_request.get_matched_carers()
        carers_sorted = sorted(carers, key=lambda c: c.average_rating, reverse=True)
        serializer = CarerProfileSerializer(carers_sorted, many=True, context={'request': request})
        return Response(serializer.data)


class BookingListCreateView(generics.ListCreateAPIView):
    serializer_class = BookingSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        if user.role == 'receiver':
            return Booking.objects.filter(care_request__receiver=user)
        elif user.role == 'carer':
            try:
                return Booking.objects.filter(carer=user.carer_profile)
            except CarerProfile.DoesNotExist:
                return Booking.objects.none()
        return Booking.objects.none()


class BookingUpdateView(generics.UpdateAPIView):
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
        new_status = request.data.get('status')
        allowed_transitions = {
            'carer': {'pending': ['accepted', 'rejected']},
            'receiver': {'accepted': ['completed'], 'pending': ['cancelled']},
        }
        role = request.user.role
        allowed = allowed_transitions.get(role, {}).get(booking.status, [])
        if new_status not in allowed:
            return Response(
                {'error': f'Cannot transition from {booking.status} to {new_status}'},
                status=status.HTTP_400_BAD_REQUEST
            )
        booking.status = new_status
        booking.save()
        return Response(BookingSerializer(booking).data)


class ReviewListCreateView(generics.ListCreateAPIView):
    serializer_class = ReviewSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        carer_pk = self.kwargs.get('carer_pk')
        return Review.objects.filter(carer_id=carer_pk).select_related('reviewer')

    def perform_create(self, serializer):
        carer = CarerProfile.objects.get(pk=self.kwargs['carer_pk'])
        serializer.save(reviewer=self.request.user, carer=carer)
