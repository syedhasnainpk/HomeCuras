from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views import View
from django.contrib import messages
from django.db.models import Q
from .models import CarerProfile, CareRequest, Booking, Review, iban_validator
from .forms import CarerProfileForm, CareRequestForm, ReviewForm, AvailabilityForm
from django.core.exceptions import ValidationError


class RoleRequiredMixin:
    required_role = None

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('accounts:login')
        if self.required_role and request.user.role != self.required_role:
            messages.error(request, 'You do not have permission to access this page.')
            return redirect('care:dashboard')
        return super().dispatch(request, *args, **kwargs)


class DashboardView(LoginRequiredMixin, View):
    login_url = '/accounts/login/'

    def get(self, request):
        if request.user.role == 'carer':
            return redirect('care:carer_dashboard')
        elif request.user.role == 'receiver':
            return redirect('care:receiver_dashboard')
        return redirect('/admin/')


class CarerDashboardView(LoginRequiredMixin, RoleRequiredMixin, View):
    required_role = 'carer'
    template_name = 'care/carer_dashboard.html'

    def get(self, request):
        try:
            profile = request.user.carer_profile
        except CarerProfile.DoesNotExist:
            profile = None

        bookings = Booking.objects.filter(
            carer=profile
        ).select_related('care_request', 'care_request__receiver') if profile else []

        # While a carer has an accepted (in-progress) job, they shouldn't see
        # or be able to take on any other request until it's wrapped up.
        is_busy = profile.has_active_booking if profile else False
        active_booking = bookings.filter(status='accepted').first() if profile else None

        open_requests = CareRequest.objects.filter(
            required_carer_type=profile.category,
            status='open'
        ).select_related('receiver') if (profile and not is_busy) else []

        avail_form = AvailabilityForm(instance=profile) if profile else None

        return render(request, self.template_name, {
            'profile': profile,
            'bookings': bookings,
            'open_requests': open_requests,
            'is_busy': is_busy,
            'active_booking': active_booking,
            'avail_form': avail_form,
        })


class ReceiverDashboardView(LoginRequiredMixin, RoleRequiredMixin, View):
    required_role = 'receiver'
    template_name = 'care/receiver_dashboard.html'

    def get(self, request):
        my_requests = CareRequest.objects.filter(
            receiver=request.user
        ).prefetch_related('bookings')

        my_bookings = Booking.objects.filter(
            care_request__receiver=request.user
        ).select_related('carer', 'carer__user', 'care_request')

        return render(request, self.template_name, {
            'my_requests': my_requests,
            'my_bookings': my_bookings,
        })


class CarerOnboardingView(LoginRequiredMixin, RoleRequiredMixin, View):
    """Practitioner onboarding — identity + credential verification."""
    required_role = 'carer'
    template_name = 'care/onboarding.html'

    def _profile(self, request):
        profile, _ = CarerProfile.objects.get_or_create(user=request.user)
        return profile

    def _credentials(self, profile):
        return [
            {'name': 'degree', 'title': 'Nursing Degree / Diploma',
             'subtitle': 'Scanned copy of your highest qualification',
             'icon': 'verified_user', 'uploaded': bool(profile.degree)},
            {'name': 'pnc_card', 'title': 'PNC Registration Card',
             'subtitle': 'Valid Pakistan Nursing Council ID',
             'icon': 'badge', 'uploaded': bool(profile.pnc_card)},
            {'name': 'work_experience', 'title': 'Work Experience Certificate',
             'subtitle': 'Required for senior positions (optional)',
             'icon': 'description', 'uploaded': bool(profile.work_experience)},
        ]

    def get(self, request):
        profile = self._profile(request)
        return render(request, self.template_name, {
            'profile': profile,
            'credentials': self._credentials(profile),
        })

    def post(self, request):
        profile = self._profile(request)

        # Identity
        profile.cnic_number = request.POST.get('cnic_number', '').strip()
        legal_name = request.POST.get('full_legal_name', '').strip()
        if legal_name:
            request.user.name = legal_name
            request.user.save(update_fields=['name'])

        # Bank details — where payouts (85% of each completed booking) are sent.
        profile.bank_account_title = request.POST.get('bank_account_title', '').strip()
        profile.bank_name = request.POST.get('bank_name', '').strip()
        iban = request.POST.get('iban', '').strip().upper().replace(' ', '')
        profile.iban = iban

        # Files (only overwrite when a new file is provided)
        for field in ('cnic_front', 'cnic_back', 'degree', 'pnc_card', 'work_experience'):
            f = request.FILES.get(field)
            if f:
                setattr(profile, field, f)

        if iban:
            try:
                iban_validator(iban)
            except ValidationError:
                messages.error(request, "That IBAN doesn't look valid — please double check it.")
                return render(request, self.template_name, {
                    'profile': profile,
                    'credentials': self._credentials(profile),
                })

        # Mark submitted once the required docs + bank details are present.
        required = [profile.cnic_front, profile.cnic_back, profile.degree, profile.pnc_card]
        if all(required) and profile.bank_details_complete:
            profile.documents_submitted = True

        profile.save()

        if profile.documents_submitted:
            messages.success(request, 'Documents submitted! Our team will verify them within 24–48 hours.')
        else:
            messages.info(request, 'Progress saved. Upload the remaining required documents to complete onboarding.')
        return redirect('care:carer_dashboard')


class SetupCarerProfileView(LoginRequiredMixin, RoleRequiredMixin, View):
    required_role = 'carer'
    template_name = 'care/setup_profile.html'

    def get(self, request):
        try:
            profile = request.user.carer_profile
            form = CarerProfileForm(instance=profile)
        except CarerProfile.DoesNotExist:
            form = CarerProfileForm()
        return render(request, self.template_name, {'form': form})

    def post(self, request):
        try:
            profile = request.user.carer_profile
            form = CarerProfileForm(request.POST, request.FILES, instance=profile)
        except CarerProfile.DoesNotExist:
            form = CarerProfileForm(request.POST, request.FILES)

        if form.is_valid():
            profile = form.save(commit=False)
            profile.user = request.user
            profile.save()
            messages.success(request, 'Profile updated successfully.')
            return redirect('care:carer_dashboard')
        return render(request, self.template_name, {'form': form})


class UpdateAvailabilityView(LoginRequiredMixin, RoleRequiredMixin, View):
    required_role = 'carer'

    def post(self, request):
        try:
            profile = request.user.carer_profile
        except CarerProfile.DoesNotExist:
            messages.error(request, 'Please set up your profile first.')
            return redirect('care:setup_profile')

        new_status = request.POST.get('availability_status')
        lat = request.POST.get('latitude')
        lng = request.POST.get('longitude')

        # Location is mandatory to go online — patients rely on it to see
        # distance, and carers without it shouldn't be matched at all.
        # (Going offline never needs it.)
        if new_status == 'online':
            try:
                lat_f, lng_f = float(lat), float(lng)
            except (TypeError, ValueError):
                messages.error(
                    request,
                    'HomeCuras requires location access to go online — please allow '
                    'location permission for this site and try again.'
                )
                return redirect('care:carer_dashboard')

        form = AvailabilityForm(request.POST, instance=profile)
        if form.is_valid():
            profile = form.save(commit=False)
            if new_status == 'online':
                profile.latitude = lat_f
                profile.longitude = lng_f
            profile.save()
            messages.success(request, 'Availability updated.')
        return redirect('care:carer_dashboard')


class CreateCareRequestView(LoginRequiredMixin, RoleRequiredMixin, View):
    required_role = 'receiver'
    template_name = 'care/create_request.html'

    def get(self, request):
        active = CareRequest.get_active_for(request.user)
        if active:
            messages.info(
                request,
                "You already have an active care request — complete or cancel it "
                "before posting a new one."
            )
            return redirect('care:request_detail', pk=active.pk)
        form = CareRequestForm()
        return render(request, self.template_name, {'form': form})

    def post(self, request):
        active = CareRequest.get_active_for(request.user)
        if active:
            messages.error(
                request,
                "You already have an active care request — complete or cancel it "
                "before posting a new one."
            )
            return redirect('care:request_detail', pk=active.pk)

        form = CareRequestForm(request.POST)

        # Location is mandatory — carers need it to see distance, and
        # matching quality depends on it, so we don't accept requests without it.
        lat = request.POST.get('latitude')
        lng = request.POST.get('longitude')
        try:
            float(lat)
            float(lng)
            has_location = True
        except (TypeError, ValueError):
            has_location = False

        if not has_location:
            messages.error(
                request,
                'HomeCuras requires location access to post a care request — please '
                'allow location permission for this site and try again.'
            )
            return render(request, self.template_name, {'form': form, 'location_denied': True})

        if form.is_valid():
            care_request = form.save(commit=False)
            care_request.receiver = request.user
            care_request.save()
            messages.success(request, 'Your care request has been posted.')
            return redirect('care:request_detail', pk=care_request.pk)
        return render(request, self.template_name, {'form': form})


class CancelCareRequestView(LoginRequiredMixin, RoleRequiredMixin, View):
    """Lets a receiver end their own request before any carer's quote has
    been accepted — freeing them up to post a new one."""
    required_role = 'receiver'

    def post(self, request, pk):
        care_request = get_object_or_404(CareRequest, pk=pk, receiver=request.user)

        if care_request.status != 'open':
            messages.error(request, 'This request can no longer be cancelled — a carer is already booked.')
            return redirect('care:request_detail', pk=pk)

        care_request.status = 'cancelled'
        care_request.save(update_fields=['status'])
        Booking.objects.filter(care_request=care_request, status='pending').update(status='cancelled')
        messages.success(request, 'Your care request has been cancelled.')
        return redirect('care:receiver_dashboard')


class CareRequestDetailView(LoginRequiredMixin, View):
    template_name = 'care/request_detail.html'

    def get(self, request, pk):
        care_request = get_object_or_404(CareRequest, pk=pk)

        # Only the request's own receiver, or any carer (who may want to
        # quote on it), can view this page — nobody else, including admin
        # or any other role, gets access to a patient's private request.
        if request.user.role != 'carer' and care_request.receiver != request.user:
            messages.error(request, 'Access denied.')
            return redirect('care:dashboard')

        bids = []
        existing_booking = None

        if request.user.role == 'receiver':
            # Quotes (bids) received from carers for this request.
            bids = care_request.bookings.select_related('carer', 'carer__user').prefetch_related('carer__reviews')

        if request.user.role == 'carer':
            try:
                cp = request.user.carer_profile
                existing_booking = Booking.objects.filter(
                    care_request=care_request, carer=cp
                ).first()
            except CarerProfile.DoesNotExist:
                cp = None
            self._carer_profile = cp

        return render(request, self.template_name, {
            'care_request': care_request,
            'bids': bids,
            'existing_booking': existing_booking,
            'carer_profile': getattr(self, '_carer_profile', None),
        })


class SubmitBidView(LoginRequiredMixin, RoleRequiredMixin, View):
    """A carer quotes their price for a specific request (inDrive-style)."""
    required_role = 'carer'

    def post(self, request, request_pk):
        care_request = get_object_or_404(CareRequest, pk=request_pk)
        try:
            profile = request.user.carer_profile
        except CarerProfile.DoesNotExist:
            messages.error(request, 'Complete your provider profile first.')
            return redirect('care:carer_dashboard')

        if not profile.is_verified:
            messages.error(request, 'Your account must be verified before you can send quotes.')
            return redirect('care:carer_dashboard')

        if profile.has_active_booking:
            messages.error(request, 'You have an active booking — complete it before quoting on new requests.')
            return redirect('care:carer_dashboard')

        try:
            amount = float(request.POST.get('bid_amount', ''))
            if amount <= 0:
                raise ValueError
        except (TypeError, ValueError):
            messages.error(request, 'Enter a valid quote amount.')
            return redirect('care:request_detail', pk=request_pk)

        booking, created = Booking.objects.get_or_create(
            care_request=care_request, carer=profile,
            defaults={'bid_amount': amount, 'status': 'pending'},
        )
        if not created:
            booking.bid_amount = amount
            booking.status = 'pending'
            booking.save(update_fields=['bid_amount', 'status'])
            messages.success(request, 'Your quote was updated.')
        else:
            messages.success(request, f'Quote of ${amount:.2f} sent to {care_request.receiver.name}.')
        return redirect('care:request_detail', pk=request_pk)


class UpdateBookingStatusView(LoginRequiredMixin, View):
    def post(self, request, pk):
        booking = get_object_or_404(Booking, pk=pk)
        new_status = request.POST.get('status')

        if request.user.role == 'carer':
            try:
                if booking.carer != request.user.carer_profile:
                    messages.error(request, 'Access denied.')
                    return redirect('care:carer_dashboard')
            except CarerProfile.DoesNotExist:
                messages.error(request, 'Profile not found.')
                return redirect('care:carer_dashboard')

            # A carer may withdraw a quote that hasn't been accepted yet.
            if new_status == 'cancelled' and booking.status == 'pending':
                booking.status = 'cancelled'
                booking.save()
                messages.success(request, 'Quote withdrawn.')

        elif request.user.role == 'receiver':
            if booking.care_request.receiver != request.user:
                messages.error(request, 'Access denied.')
                return redirect('care:receiver_dashboard')

            # Receiver accepts / rejects a carer's quote, or completes the job.
            if new_status in ('accepted', 'rejected') and booking.status == 'pending':
                booking.status = new_status
                booking.save()
                if new_status == 'accepted':
                    booking.care_request.status = 'in_progress'
                    booking.care_request.save()
                    messages.success(request, f'Quote accepted — authorize payment to confirm with {booking.carer.user.name}.')
                else:
                    messages.success(request, 'Quote declined.')
            elif new_status == 'completed' and booking.status == 'accepted':
                booking.status = 'completed'
                booking.save()
                booking.care_request.status = 'completed'
                booking.care_request.save()
                messages.success(request, 'Booking marked as completed.')

        return redirect(request.META.get('HTTP_REFERER', 'care:dashboard'))


class TrackingView(LoginRequiredMixin, View):
    """Live map — unlocked once the patient has transferred payment for an
    accepted quote. Both sides can see each other's location in real time
    until the care visit is marked complete."""
    template_name = 'care/tracking.html'

    def get(self, request, pk):
        booking = get_object_or_404(
            Booking.objects.select_related('care_request', 'carer__user', 'care_request__receiver'),
            pk=pk
        )

        is_receiver = booking.care_request.receiver_id == request.user.id
        is_carer = (
            request.user.role == 'carer'
            and getattr(request.user, 'carer_profile', None)
            and booking.carer_id == request.user.carer_profile.id
        )
        if not (is_receiver or is_carer):
            messages.error(request, 'Access denied.')
            return redirect('care:dashboard')

        if booking.status not in ('accepted', 'completed'):
            messages.error(request, 'This booking is not confirmed yet.')
            return redirect('care:request_detail', pk=booking.care_request_id)

        if not booking.is_paid:
            messages.info(request, 'Authorize payment first to unlock live tracking.')
            return redirect('payments:checkout', booking_id=booking.id)

        role = 'carer' if is_carer else 'patient'
        other_user = booking.carer.user if role == 'patient' else booking.care_request.receiver

        return render(request, self.template_name, {
            'booking': booking,
            'role': role,
            'other_user': other_user,
        })


class CarerListView(View):
    """Browse carers — for care receivers only. Carers have their own
    dashboard listing matching requests, not a competitor directory."""
    template_name = 'care/carer_list.html'

    def get(self, request):
        if request.user.is_authenticated and request.user.role == 'carer':
            messages.info(request, "This page is for care receivers looking for a carer.")
            return redirect('care:carer_dashboard')

        carers = CarerProfile.objects.select_related('user').prefetch_related('reviews')

        category = request.GET.get('category', '')
        availability = request.GET.get('availability', '')
        search = request.GET.get('search', '')
        sort = request.GET.get('sort', 'rating')

        if category:
            carers = carers.filter(category=category)
        if availability:
            carers = carers.filter(availability_status=availability)
        if search:
            carers = carers.filter(
                Q(user__name__icontains=search) |
                Q(bio__icontains=search) |
                Q(location__icontains=search)
            )

        carers = list(carers)

        if sort == 'rating':
            carers.sort(key=lambda c: c.average_rating, reverse=True)
        elif sort == 'experience':
            carers.sort(key=lambda c: c.years_of_experience, reverse=True)

        from .models import CarerProfile as CP
        categories = CP.CATEGORY_CHOICES
        availabilities = CP.AVAILABILITY_CHOICES

        return render(request, self.template_name, {
            'carers': carers,
            'categories': categories,
            'availabilities': availabilities,
            'selected_category': category,
            'selected_availability': availability,
            'search_query': search,
            'sort': sort,
        })


class CarerProfileDetailView(View):
    template_name = 'care/carer_profile.html'

    def get(self, request, pk):
        profile = get_object_or_404(CarerProfile.objects.select_related('user').prefetch_related('reviews__reviewer'), pk=pk)
        review_form = ReviewForm() if request.user.is_authenticated and request.user.role == 'receiver' else None
        user_review = None
        can_review = False

        if request.user.is_authenticated and request.user.role == 'receiver':
            user_review = Review.objects.filter(carer=profile, reviewer=request.user).first()
            can_review = Booking.objects.filter(
                care_request__receiver=request.user,
                carer=profile,
                status='completed'
            ).exists() and not user_review

        return render(request, self.template_name, {
            'profile': profile,
            'reviews': profile.reviews.all()[:10],
            'review_form': review_form,
            'user_review': user_review,
            'can_review': can_review,
        })


class SubmitReviewView(LoginRequiredMixin, RoleRequiredMixin, View):
    required_role = 'receiver'

    def post(self, request, carer_pk):
        profile = get_object_or_404(CarerProfile, pk=carer_pk)

        if Review.objects.filter(carer=profile, reviewer=request.user).exists():
            messages.warning(request, 'You have already reviewed this carer.')
            return redirect('care:carer_profile', pk=carer_pk)

        form = ReviewForm(request.POST)
        if form.is_valid():
            review = form.save(commit=False)
            review.carer = profile
            review.reviewer = request.user
            review.save()
            messages.success(request, 'Your review has been submitted.')
        else:
            messages.error(request, 'Invalid review data.')

        return redirect('care:carer_profile', pk=carer_pk)
