from django.contrib import admin
from .models import CarerProfile, CareRequest, Booking, Review


@admin.register(CarerProfile)
class CarerProfileAdmin(admin.ModelAdmin):
    list_display = ['user', 'category', 'is_verified', 'has_iban', 'availability_status', 'years_of_experience', 'average_rating']
    list_filter = ['category', 'availability_status', 'is_verified']
    search_fields = ['user__name', 'user__email', 'location', 'iban']
    list_editable = ['is_verified', 'availability_status']
    fields = [
        'user', 'category', 'bio', 'years_of_experience',
        'location', 'profile_picture', 'availability_status', 'is_verified',
        'cnic_front', 'cnic_back', 'degree', 'pnc_card',
        'bank_account_title', 'bank_name', 'iban',
    ]

    def has_iban(self, obj):
        return obj.bank_details_complete
    has_iban.short_description = 'Bank details'
    has_iban.boolean = True

    def average_rating(self, obj):
        return obj.average_rating
    average_rating.short_description = 'Avg Rating'


@admin.register(CareRequest)
class CareRequestAdmin(admin.ModelAdmin):
    list_display = ['title', 'receiver', 'required_carer_type', 'location', 'status', 'created_at']
    list_filter = ['status', 'required_carer_type']
    search_fields = ['title', 'receiver__name', 'location']
    list_editable = ['status']
    date_hierarchy = 'created_at'


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = ['care_request', 'carer', 'status', 'created_at']
    list_filter = ['status']
    search_fields = ['care_request__title', 'carer__user__name']
    list_editable = ['status']
    date_hierarchy = 'created_at'


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ['carer', 'reviewer', 'rating', 'created_at']
    list_filter = ['rating']
    search_fields = ['carer__user__name', 'reviewer__name']
    date_hierarchy = 'created_at'
