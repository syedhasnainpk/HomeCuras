from django.shortcuts import render, redirect
from django.contrib.auth import login, logout, get_user_model
from django.contrib.auth.views import LoginView
from django.views import View
from django.contrib import messages
from django.core import signing
from django.http import HttpResponseBadRequest
from .forms import RegisterForm, LoginForm


def _carer_choices():
    from care.models import CarerProfile
    return {
        'category_choices': CarerProfile.CATEGORY_CHOICES,
        'availability_choices': CarerProfile.AVAILABILITY_CHOICES,
    }


class RegisterView(View):
    template_name = 'accounts/register.html'

    def get(self, request):
        if request.user.is_authenticated:
            return redirect('care:dashboard')
        form = RegisterForm()
        return render(request, self.template_name, {'form': form, **_carer_choices()})

    def post(self, request):
        form = RegisterForm(request.POST)
        if form.is_valid():
            user = form.save()
            # For carers, also create their provider profile + verification docs.
            if user.role == 'carer':
                from care.models import CarerProfile
                CarerProfile.objects.create(
                    user=user,
                    category=request.POST.get('category') or 'caregiver',
                    years_of_experience=request.POST.get('years_of_experience') or 0,
                    availability_status='offline',  # go online later to start working
                    location=request.POST.get('location', ''),
                    bio=request.POST.get('bio', ''),
                )
                login(request, user)
                messages.success(request, f'Welcome, {user.name}! Next, complete your practitioner onboarding.')
                return redirect('care:onboarding')
            login(request, user)
            messages.success(request, f'Welcome, {user.name}! Your account has been created.')
            return redirect('care:dashboard')
        return render(request, self.template_name, {'form': form, **_carer_choices()})


class CustomLoginView(LoginView):
    template_name = 'accounts/login.html'
    authentication_form = LoginForm

    def get(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect('care:dashboard')
        return super().get(request, *args, **kwargs)


class LogoutView(View):
    def post(self, request):
        logout(request)
        return redirect('accounts:login')


MOBILE_LOGIN_SALT = 'homecuras.mobile-auto-login'


def safe_next(value, default='/care/dashboard/'):
    """A same-site absolute path or the default. Rejects '//host', backslash-host,
    schemes, control characters - anything a browser could treat as off-site."""
    bs = chr(92)
    if not isinstance(value, str) or not value.startswith('/') or value.startswith(('//', '/' + bs)):
        return default
    low = value.lower()
    if any(ord(c) < 32 for c in value) or bs in value or any(t in low for t in ('%09', '%0a', '%0d', '%5c', '%2f%2f')):
        return default
    return value


class MobileAutoLoginView(View):
    """Where the Flutter app's embedded browser (WebView) lands with a
    short-lived signed token (minted by MobileLoginLinkAPIView) to pick up a
    real Django session — used only to show the existing, already-built web
    checkout page for a payment, without reimplementing it natively."""

    def get(self, request, token):
        try:
            user_id = signing.loads(token, salt=MOBILE_LOGIN_SALT, max_age=60)
        except signing.BadSignature:
            return HttpResponseBadRequest('This login link is invalid or has expired.')

        try:
            user = get_user_model().objects.get(pk=user_id, is_active=True)
        except get_user_model().DoesNotExist:
            return HttpResponseBadRequest('Account not found.')

        login(request, user)

        return redirect(safe_next(request.GET.get('next')))
