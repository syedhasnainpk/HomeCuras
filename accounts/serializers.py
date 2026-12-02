from rest_framework import serializers
from rest_framework_simplejwt.tokens import RefreshToken
from django.contrib.auth import authenticate
from .models import CustomUser


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, min_length=6)
    confirm_password = serializers.CharField(write_only=True)

    # Carer-only, optional for a receiver registration. Mirrors the web
    # registration flow, which also creates a CarerProfile at signup time.
    category = serializers.CharField(write_only=True, required=False, allow_blank=True)
    years_of_experience = serializers.IntegerField(write_only=True, required=False, default=0)
    location = serializers.CharField(write_only=True, required=False, allow_blank=True)
    bio = serializers.CharField(write_only=True, required=False, allow_blank=True)

    class Meta:
        model = CustomUser
        fields = [
            'id', 'name', 'email', 'phone', 'role', 'password', 'confirm_password',
            'category', 'years_of_experience', 'location', 'bio',
        ]

    def validate(self, data):
        if data['password'] != data['confirm_password']:
            raise serializers.ValidationError({'confirm_password': 'Passwords do not match.'})
        if data.get('role') not in ['carer', 'receiver']:
            raise serializers.ValidationError({'role': 'Role must be carer or receiver.'})
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError as DjangoValidationError
        try:
            validate_password(data['password'], user=CustomUser(email=data.get('email', ''), name=data.get('name', '')))
        except DjangoValidationError as e:
            raise serializers.ValidationError({'password': list(e.messages)})
        return data

    def create(self, validated_data):
        validated_data.pop('confirm_password')
        category = validated_data.pop('category', '') or 'caregiver'
        years_of_experience = validated_data.pop('years_of_experience', 0)
        location = validated_data.pop('location', '')
        bio = validated_data.pop('bio', '')

        user = CustomUser.objects.create_user(**validated_data)

        if user.role == 'carer':
            from care.models import CarerProfile
            CarerProfile.objects.create(
                user=user,
                category=category,
                years_of_experience=years_of_experience,
                availability_status='offline',
                location=location,
                bio=bio,
            )
        return user


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)

    def validate(self, data):
        user = authenticate(username=data['email'], password=data['password'])
        if not user:
            raise serializers.ValidationError('Invalid credentials.')
        if not user.is_active:
            raise serializers.ValidationError('Account is disabled.')
        refresh = RefreshToken.for_user(user)
        return {
            'refresh': str(refresh),
            'access': str(refresh.access_token),
            'user': UserSerializer(user).data,
        }


class PublicUserSerializer(serializers.ModelSerializer):
    """What strangers may see about a user: no email, no phone."""
    class Meta:
        model = CustomUser
        fields = ['id', 'name', 'role']


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = CustomUser
        fields = ['id', 'name', 'email', 'phone', 'role', 'date_joined']
