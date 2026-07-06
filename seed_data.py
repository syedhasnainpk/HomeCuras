"""
Run with: python manage.py shell < seed_data.py
Creates a superuser, sample carers, and a sample care receiver.
"""
import django, os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'homecuras.settings')
django.setup()

from accounts.models import CustomUser
from care.models import CarerProfile, CareRequest, Review

# Superuser
if not CustomUser.objects.filter(email='admin@homecuras.com').exists():
    admin = CustomUser.objects.create_superuser(
        email='admin@homecuras.com',
        password='Admin@1234',
        name='Admin User',
    )
    print(f'Superuser created: {admin.email}')

# Sample Care Receiver
if not CustomUser.objects.filter(email='receiver@test.com').exists():
    receiver = CustomUser.objects.create_user(
        email='receiver@test.com',
        password='Test@1234',
        name='Sarah Johnson',
        phone='+1-555-0100',
        role='receiver',
    )
    print(f'Care receiver created: {receiver.email}')
else:
    receiver = CustomUser.objects.get(email='receiver@test.com')

# Sample Carers
carers_data = [
    {
        'email': 'nurse@test.com', 'name': 'Emily Carter', 'phone': '+1-555-0101',
        'profile': {
            'category': 'nurse', 'bio': 'Registered nurse with 8 years of ICU and home care experience. Specialised in post-surgical recovery and elder care.',
            'years_of_experience': 8, 'location': 'New York, NY', 'availability_status': 'online', 'is_verified': True,
        }
    },
    {
        'email': 'physio@test.com', 'name': 'Dr. Michael Osei', 'phone': '+1-555-0102',
        'profile': {
            'category': 'physiotherapist', 'bio': 'Licensed physiotherapist specialising in sports injuries, stroke rehabilitation, and mobility disorders.',
            'years_of_experience': 12, 'location': 'Brooklyn, NY', 'availability_status': 'online', 'is_verified': True,
        }
    },
    {
        'email': 'caregiver@test.com', 'name': 'Maria Santos', 'phone': '+1-555-0103',
        'profile': {
            'category': 'caregiver', 'bio': 'Compassionate home caregiver with 5 years experience supporting elderly and differently-abled individuals with daily activities.',
            'years_of_experience': 5, 'location': 'Queens, NY', 'availability_status': 'online', 'is_verified': True,
        }
    },
    {
        'email': 'mentalhealth@test.com', 'name': 'Dr. Aisha Rahman', 'phone': '+1-555-0104',
        'profile': {
            'category': 'mental_health', 'bio': 'Licensed clinical psychologist offering home-visit therapy for anxiety, depression, and trauma recovery.',
            'years_of_experience': 10, 'location': 'Manhattan, NY', 'availability_status': 'offline', 'is_verified': True,
        }
    },
    {
        'email': 'homeaide@test.com', 'name': 'James Kowalski', 'phone': '+1-555-0105',
        'profile': {
            'category': 'home_aide', 'bio': 'Certified home health aide skilled in medication management, personal hygiene assistance, and companionship for seniors.',
            'years_of_experience': 3, 'location': 'Bronx, NY', 'availability_status': 'online', 'is_verified': True,
        }
    },
]

created_carers = []
for data in carers_data:
    if not CustomUser.objects.filter(email=data['email']).exists():
        user = CustomUser.objects.create_user(
            email=data['email'],
            password='Test@1234',
            name=data['name'],
            phone=data['phone'],
            role='carer',
        )
        profile = CarerProfile.objects.create(user=user, **data['profile'])
        created_carers.append(profile)
        print(f'Carer created: {user.name} ({profile.get_category_display()})')
    else:
        user = CustomUser.objects.get(email=data['email'])
        profile = CarerProfile.objects.get(user=user)
        created_carers.append(profile)

# Sample care request
if not CareRequest.objects.filter(receiver=receiver).exists():
    req = CareRequest.objects.create(
        receiver=receiver,
        title='Need post-surgery home care for 2 weeks',
        description='I recently had knee replacement surgery and need a nurse or physiotherapist to visit daily for wound care and physical therapy exercises.',
        required_carer_type='nurse',
        location='New York, NY',
        budget=800.00,
    )
    print(f'Care request created: {req.title}')

# Sample reviews for first carer
if created_carers:
    first_carer = created_carers[0]
    if not Review.objects.filter(carer=first_carer, reviewer=receiver).exists():
        Review.objects.create(
            carer=first_carer,
            reviewer=receiver,
            rating=5,
            comment='Emily is absolutely wonderful! Very professional, kind, and thorough. Highly recommend!',
        )
        print(f'Review added for {first_carer.user.name}')

print('\n=== Seed Data Summary ===')
print('Admin:         admin@homecuras.com  / Admin@1234')
print('Care Receiver: receiver@test.com    / Test@1234')
print('Nurse:         nurse@test.com       / Test@1234')
print('Physio:        physio@test.com      / Test@1234')
print('Caregiver:     caregiver@test.com   / Test@1234')
print('Mental Health: mentalhealth@test.com/ Test@1234')
print('Home Aide:     homeaide@test.com    / Test@1234')
print('=========================\n')
