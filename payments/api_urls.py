from django.urls import path
from . import api_views

urlpatterns = [
    path('', api_views.PaymentListAPIView.as_view(), name='api-payment-list'),
    path('create-intent/', api_views.CreatePaymentIntentAPIView.as_view(), name='api-create-intent'),
    path('<int:pk>/', api_views.PaymentDetailAPIView.as_view(), name='api-payment-detail'),
    path('webhook/', api_views.StripeWebhookView.as_view(), name='api-stripe-webhook'),
    path('webhook/safepay/', api_views.SafepayWebhookView.as_view(), name='api-safepay-webhook'),
]
