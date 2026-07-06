from django.urls import path
from . import api_views

urlpatterns = [
    path('carers/', api_views.CarerProfileListView.as_view(), name='api-carer-list'),
    path('carers/<int:pk>/', api_views.CarerProfileDetailAPIView.as_view(), name='api-carer-detail'),
    path('carers/<int:carer_pk>/reviews/', api_views.ReviewListCreateView.as_view(), name='api-carer-reviews'),
    path('profile/me/', api_views.MyCarerProfileView.as_view(), name='api-my-profile'),

    path('requests/', api_views.CareRequestListCreateView.as_view(), name='api-request-list'),
    path('requests/<int:pk>/', api_views.CareRequestDetailAPIView.as_view(), name='api-request-detail'),
    path('requests/<int:pk>/matched-carers/', api_views.MatchedCarersView.as_view(), name='api-matched-carers'),

    path('bookings/', api_views.BookingListCreateView.as_view(), name='api-booking-list'),
    path('bookings/<int:pk>/', api_views.BookingUpdateView.as_view(), name='api-booking-update'),
]
