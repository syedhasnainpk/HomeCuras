from django.urls import path
from . import views

app_name = 'payments'

urlpatterns = [
    path('booking/<int:booking_id>/checkout/', views.CheckoutView.as_view(), name='checkout'),
    path('<int:payment_id>/confirm/', views.ConfirmPaymentView.as_view(), name='confirm'),
    path('safepay/return/<int:payment_id>/', views.SafepayReturnView.as_view(), name='safepay_return'),
    path('safepay/cancel/<int:payment_id>/', views.SafepayCancelView.as_view(), name='safepay_cancel'),
    path('history/', views.PaymentHistoryView.as_view(), name='history'),
]
