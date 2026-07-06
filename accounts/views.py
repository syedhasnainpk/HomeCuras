from django.shortcuts import render, redirect
from django.contrib.auth import login, logout
from django.contrib.auth.views import LoginView
from django.views import View
from django.contrib import messages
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
