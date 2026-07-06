from django.urls import path
from . import views

app_name = 'care'

urlpatterns = [
    path('dashboard/', views.DashboardView.as_view(), name='dashboard'),
    path('dashboard/carer/', views.CarerDashboardView.as_view(), name='carer_dashboard'),
    path('dashboard/receiver/', views.ReceiverDashboardView.as_view(), name='receiver_dashboard'),

    path('onboarding/', views.CarerOnboardingView.as_view(), name='onboarding'),
    path('profile/setup/', views.SetupCarerProfileView.as_view(), name='setup_profile'),
    path('profile/availability/', views.UpdateAvailabilityView.as_view(), name='update_availability'),

    path('request/create/', views.CreateCareRequestView.as_view(), name='create_request'),
    path('request/<int:pk>/', views.CareRequestDetailView.as_view(), name='request_detail'),
    path('request/<int:pk>/cancel/', views.CancelCareRequestView.as_view(), name='cancel_request'),

    path('request/<int:request_pk>/bid/', views.SubmitBidView.as_view(), name='submit_bid'),
    path('booking/<int:pk>/update/', views.UpdateBookingStatusView.as_view(), name='update_booking'),
    path('booking/<int:pk>/track/', views.TrackingView.as_view(), name='track_booking'),

    path('carers/', views.CarerListView.as_view(), name='carer_list'),
    path('carers/<int:pk>/', views.CarerProfileDetailView.as_view(), name='carer_profile'),
    path('carers/<int:carer_pk>/review/', views.SubmitReviewView.as_view(), name='submit_review'),
]
