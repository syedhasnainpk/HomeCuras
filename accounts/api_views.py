from django.conf import settings
from django.core import signing
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from .serializers import RegisterSerializer, LoginSerializer, UserSerializer
from .views import MOBILE_LOGIN_SALT, safe_next
from urllib.parse import quote
from rest_framework.throttling import AnonRateThrottle


class LoginRateThrottle(AnonRateThrottle):
    scope = 'login'


class RegisterAPIView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        if serializer.is_valid():
            user = serializer.save()
            return Response(
                {'message': 'Account created successfully.', 'user': UserSerializer(user).data},
                status=status.HTTP_201_CREATED
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class LoginAPIView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [LoginRateThrottle]

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        if serializer.is_valid():
            return Response(serializer.validated_data, status=status.HTTP_200_OK)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class MeAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user).data)


class MobileLoginLinkAPIView(APIView):
    """POST {next: '/payments/booking/5/checkout/'} -> a one-time, 60-second
    link the mobile app can open in a WebView to get a real Django session —
    used only to show the existing web checkout page for a payment, so we
    don't have to reimplement Stripe/Safepay UI natively."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        next_path = safe_next(request.data.get('next'))

        token = signing.dumps(request.user.id, salt=MOBILE_LOGIN_SALT)
        login_url = f'{settings.SITE_URL}/accounts/mobile-login/{token}/?next={quote(next_path, safe="")}'
        return Response({'login_url': login_url})
