from django import forms
from .models import CarerProfile, CareRequest, Review


class CarerProfileForm(forms.ModelForm):
    class Meta:
        model = CarerProfile
        fields = [
            'category', 'bio', 'years_of_experience',
            'profile_picture', 'location',
            'cnic_front', 'cnic_back', 'degree', 'pnc_card',
        ]
        widgets = {
            'bio': forms.Textarea(attrs={'rows': 4, 'placeholder': 'Tell care receivers about yourself...'}),
            'location': forms.TextInput(attrs={'placeholder': 'Your city or area'}),
            'years_of_experience': forms.NumberInput(attrs={'min': '0'}),
        }


class CareRequestForm(forms.ModelForm):
    class Meta:
        model = CareRequest
        fields = ['title', 'description', 'required_carer_type', 'location', 'budget', 'latitude', 'longitude']
        widgets = {
            'title': forms.TextInput(attrs={'placeholder': 'e.g. Need post-surgery home care'}),
            'description': forms.Textarea(attrs={
                'rows': 5,
                'placeholder': 'Describe your condition, what help you need, schedule, etc.'
            }),
            'location': forms.TextInput(attrs={'placeholder': 'Your location'}),
            'budget': forms.NumberInput(attrs={'placeholder': 'Optional budget in $', 'min': '0'}),
            'latitude': forms.HiddenInput(),
            'longitude': forms.HiddenInput(),
        }
        labels = {
            'required_carer_type': 'Type of Carer Needed',
        }


class ReviewForm(forms.ModelForm):
    rating = forms.ChoiceField(
        choices=[(i, f'{i} Star{"s" if i > 1 else ""}') for i in range(1, 6)],
        widget=forms.RadioSelect(attrs={'class': 'star-radio'}),
    )

    class Meta:
        model = Review
        fields = ['rating', 'comment']
        widgets = {
            'comment': forms.Textarea(attrs={'rows': 3, 'placeholder': 'Share your experience (optional)'}),
        }


class AvailabilityForm(forms.ModelForm):
    class Meta:
        model = CarerProfile
        fields = ['availability_status']
