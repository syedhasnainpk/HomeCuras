"""
Rich demo data for screenshots / portfolio shots.

    python manage.py shell < seed_demo.py

Idempotent: re-running wipes only the *@demo.com users it created and rebuilds
them. All demo passwords are Test@1234. Real (non-demo) data is untouched.
"""
import os
import random
from datetime import timedelta
from decimal import Decimal

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'homecuras.settings')
django.setup()

from django.utils import timezone

from accounts.models import CustomUser
from care.models import Booking, CarerProfile, CareRequest, Review
from chat.models import ChatRoom, Message
from notifications.models import Notification
from payments.models import Payment, Transaction

random.seed(7)
NOW = timezone.now()
PW = 'Test@1234'
FEE = Decimal('0.15')

CustomUser.objects.filter(email__endswith='@demo.com').delete()

# Islamabad / Rawalpindi coordinates
AREAS = {
    'F-8, Islamabad': (33.7100, 73.0370),
    'F-10, Islamabad': (33.6940, 73.0120),
    'G-9, Islamabad': (33.6980, 73.0300),
    'G-11, Islamabad': (33.6700, 72.9900),
    'E-11, Islamabad': (33.7000, 72.9800),
    'I-8, Islamabad': (33.6650, 73.0750),
    'Blue Area, Islamabad': (33.7100, 73.0600),
    'DHA Phase 2, Islamabad': (33.5290, 73.1400),
    'Bahria Town, Rawalpindi': (33.5400, 73.1100),
    'Saddar, Rawalpindi': (33.5970, 73.0480),
    'Satellite Town, Rawalpindi': (33.6330, 73.0680),
}


def user(email, name, role, phone):
    return CustomUser.objects.create_user(email=email, password=PW, name=name, phone=phone, role=role)


def carer(email, name, category, years, area, bio, online=True, bank='Meezan Bank'):
    u = user(email, name, 'carer', '+92 3' + str(random.randint(0, 4)) + str(random.randint(10000000, 99999999)))
    lat, lng = AREAS[area]
    return CarerProfile.objects.create(
        user=u, category=category, years_of_experience=years, location=area, bio=bio,
        availability_status='online' if online else 'offline', is_verified=True,
        documents_submitted=True, latitude=lat + random.uniform(-.004, .004), longitude=lng + random.uniform(-.004, .004),
        cnic_number='35202-' + str(random.randint(1000000, 9999999)) + '-' + str(random.randint(1, 9)),
        bank_account_title=name, bank_name=bank, iban='PK36MEZN0000' + str(random.randint(10**11, 10**12 - 1)),
    )


def patient(email, name):
    return user(email, name, 'receiver', '+92 3' + str(random.randint(0, 4)) + str(random.randint(10000000, 99999999)))


def request_for(p, title, desc, ctype, area, budget, status='open', days_ago=0):
    lat, lng = AREAS[area]
    r = CareRequest.objects.create(
        receiver=p, title=title, description=desc, required_carer_type=ctype, location=area,
        latitude=lat, longitude=lng, budget=Decimal(budget),
    )
    CareRequest.objects.filter(pk=r.pk).update(status=status, created_at=NOW - timedelta(days=days_ago, hours=1))
    return r


def book(req, c, bid, status='pending', days_ago=0, msg=''):
    b = Booking.objects.create(care_request=req, carer=c, bid_amount=Decimal(bid), message=msg)
    Booking.objects.filter(pk=b.pk).update(status=status, created_at=NOW - timedelta(days=days_ago, minutes=30))
    b.refresh_from_db()
    return b


def pay(b, status='succeeded', days_ago=0):
    amt = b.bid_amount
    fee = (amt * FEE).quantize(Decimal('0.01'))
    p = Payment.objects.create(
        booking=b, payer=b.care_request.receiver, amount=amt, platform_fee=fee, currency='usd',
        status=status, provider='mock', stripe_payment_intent_id=f'pi_demo_{b.pk}',
    )
    Payment.objects.filter(pk=p.pk).update(created_at=NOW - timedelta(days=days_ago))
    if status == 'succeeded':
        Transaction.objects.create(payment=p, transaction_type='capture', amount=amt, status='succeeded')
        Transaction.objects.create(payment=p, transaction_type='fee', amount=fee, status='succeeded')
        Transaction.objects.create(payment=p, transaction_type='payout', amount=amt - fee, status='succeeded')
    return p


def chat(b, lines):
    room = ChatRoom.objects.create(booking=b)
    room.participants.add(b.care_request.receiver, b.carer.user)
    t = NOW - timedelta(minutes=len(lines) * 4)
    for i, (who, text) in enumerate(lines):
        sender = b.care_request.receiver if who == 'p' else b.carer.user
        m = Message.objects.create(room=room, sender=sender, content=text, is_read=True)
        Message.objects.filter(pk=m.pk).update(created_at=t + timedelta(minutes=i * 4))


# ───────────────────────── Carers ─────────────────────────
hira = carer('hira@demo.com', 'Hira Siddiqui', 'nurse', 9, 'F-10, Islamabad',
             'Registered nurse with 9 years in ICU and home care. Post-surgical wound care, IV therapy and elder care.')
nadia = carer('nadia@demo.com', 'Nadia Farooq', 'nurse', 7, 'G-9, Islamabad',
              'Critical-care trained nurse. Calm, punctual and thorough with post-operative recovery at home.')
rabia = carer('rabia@demo.com', 'Rabia Anwar', 'nurse', 6, 'F-8, Islamabad',
              'BSc Nursing, 6 years of experience in cardiac and surgical wards.')
tahir = carer('tahir@demo.com', 'Tahir Mehmood', 'nurse', 11, 'Blue Area, Islamabad',
              'Senior nurse specialising in dressing, injections and diabetic care for seniors.')
mariam = carer('mariam@demo.com', 'Mariam Aslam', 'nurse', 4, 'I-8, Islamabad',
               'Friendly, detail-oriented nurse. Medication management and vitals monitoring.')
faisal = carer('faisal@demo.com', 'Faisal Qureshi', 'nurse', 8, 'Satellite Town, Rawalpindi',
               'Home-care nurse with a background in orthopaedic recovery and catheter care.')
physio = carer('omar.physio@demo.com', 'Dr. Omar Siddiqui', 'physiotherapist', 12, 'F-8, Islamabad',
               'Licensed physiotherapist: stroke rehab, sports injuries and mobility training.')
aide = carer('sadia@demo.com', 'Sadia Noreen', 'home_aide', 5, 'G-11, Islamabad',
             'Certified home health aide: personal care, mobility support and companionship.')

# ───────────────────────── Past patients + completed jobs (earnings, reviews) ─────────────────────────
history_people = [
    ('farah@demo.com', 'Farah Nadeem', 'F-8, Islamabad'),
    ('kamran@demo.com', 'Kamran Butt', 'G-9, Islamabad'),
    ('lubna@demo.com', 'Lubna Hashmi', 'E-11, Islamabad'),
    ('asad@demo.com', 'Asad Mirza', 'Blue Area, Islamabad'),
    ('noor@demo.com', 'Noor Fatima', 'I-8, Islamabad'),
    ('hamza@demo.com', 'Hamza Rauf', 'Saddar, Rawalpindi'),
    ('iqra@demo.com', 'Iqra Javed', 'F-10, Islamabad'),
]
jobs = [
    ('Elderly mother - daily BP and sugar checks', 'Need a nurse to check vitals and manage medication for my 78-year-old mother.', '60'),
    ('Post-surgery dressing change', 'Appendectomy dressing changes for a week, twice daily.', '85'),
    ('IV drip administration at home', 'Doctor prescribed a 3-day IV course. Need a trained nurse.', '70'),
    ('Wound care after knee surgery', 'Daily wound cleaning and dressing, plus mobility checks.', '95'),
    ('Insulin and diabetic care', 'Daily insulin injections and glucose monitoring for my father.', '55'),
    ('Night-shift care for newborn + mother', 'Overnight nursing support for the first week.', '120'),
    ('Catheter care for bedridden patient', 'Routine catheter and hygiene care, 5 visits.', '80'),
]
comments = [
    'Hira was incredibly professional and kind. My mother felt at ease from the first visit.',
    'On time, clean and very knowledgeable. Explained everything clearly.',
    'Fantastic care. Will definitely book again.',
    'Gentle and skilled. Couldn\'t have asked for better.',
    'Very reassuring presence - great communication throughout.',
    'Highly recommended for post-surgery care.',
    'Prompt, polite and careful. Five stars.',
]
for i, ((em, nm, area), (title, desc, amt)) in enumerate(zip(history_people, jobs)):
    p = patient(em, nm)
    req = request_for(p, title, desc, 'nurse', area, amt, status='completed', days_ago=3 + i * 4)
    b = book(req, hira, amt, status='completed', days_ago=3 + i * 4)
    pay(b, 'succeeded', days_ago=2 + i * 4)
    Review.objects.create(carer=hira, reviewer=p, booking=b, rating=5 if i != 3 else 4, comment=comments[i])
    # a few reviews for the other nurses so quote cards show ratings
    for other, rating in ((rabia, 5), (tahir, 4), (mariam, 5), (faisal, 4), (nadia, 5)):
        if i < 4 and not Review.objects.filter(carer=other, reviewer=p).exists():
            Review.objects.create(carer=other, reviewer=p, rating=rating, comment='Great nurse, would recommend.')

# ───────────────────────── Scene A: patient with live quotes ─────────────────────────
ayesha = patient('ayesha@demo.com', 'Ayesha Khan')
reqA = request_for(
    ayesha, 'Post-surgery wound care & dressing',
    'I had a knee replacement last week and need a qualified nurse to visit daily for wound care, '
    'dressing changes and to help with my mobility exercises. Evening visits preferred.',
    'nurse', 'F-8, Islamabad', '90')
for c, bid, m in [(rabia, '80', 'Available today, 6 pm. Happy to do daily visits.'),
                  (hira, '75', 'I can be there within 30 minutes.'),
                  (tahir, '95', 'Senior nurse, dressing specialist. Flexible timings.'),
                  (mariam, '70', 'Can start tomorrow morning.')]:
    book(reqA, c, bid, 'pending', msg=m)

# ───────────────────────── Scene B: feed of open requests for the carer dashboard ─────────────────────────
feed = [
    ('usman@demo.com', 'Usman Tariq', 'Insulin & vitals for my father', 'Father (72) needs daily insulin injection and BP checks in the morning.', 'G-9, Islamabad', '60'),
    ('sana@demo.com', 'Sana Malik', 'IV antibiotics at home', 'Prescribed 3-day IV antibiotic course; need an experienced nurse for cannula and drip.', 'F-10, Islamabad', '85'),
    ('zainab@demo.com', 'Zainab Raza', 'Wound dressing after C-section', 'Need dressing checks and guidance for the first two weeks.', 'I-8, Islamabad', '70'),
    ('osman@demo.com', 'Osman Farid', 'Night nursing for elderly mother', 'Overnight monitoring for mother recovering from a stroke.', 'E-11, Islamabad', '110'),
]
for em, nm, title, desc, area, amt in feed:
    request_for(patient(em, nm), title, desc, 'nurse', area, amt)

# ───────────────────────── Scene C: paid & in-progress, live tracking ─────────────────────────
imran = patient('imran@demo.com', 'Imran Shah')
reqC = request_for(imran, 'Daily catheter & wound care', 'Elderly father, bedridden after hip surgery. Needs a trained nurse for daily care.',
                   'nurse', 'F-10, Islamabad', '100', status='in_progress')
bC = book(reqC, nadia, '90', 'accepted', msg='On my way, ETA 12 minutes.')
pay(bC, 'requires_capture')
pat = AREAS['F-10, Islamabad']
Booking.objects.filter(pk=bC.pk).update(
    patient_lat=pat[0], patient_lng=pat[1],
    carer_lat=33.7015, carer_lng=73.0145, location_updated_at=NOW)
chat(bC, [('p', 'Assalam o Alaikum, are you on the way?'),
          ('c', 'Walaikum Assalam! Yes, leaving G-9 now. ETA 12 minutes.'),
          ('p', 'Perfect. The gate is open, house 21, street 5.'),
          ('c', 'Got it, see you shortly.')])

# ───────────────────────── Notifications ─────────────────────────
for title, body, typ in [
    ('New quote received', 'Rabia Anwar quoted $80 on "Post-surgery wound care & dressing".', 'booking'),
    ('New quote received', 'Hira Siddiqui quoted $75 on "Post-surgery wound care & dressing".', 'booking'),
    ('New quote received', 'Tahir Mehmood quoted $95 on "Post-surgery wound care & dressing".', 'booking'),
]:
    Notification.objects.create(recipient=ayesha, notification_type=typ, title=title, body=body)
for title, body, typ in [
    ('New request nearby', 'Usman Tariq needs a nurse in G-9, Islamabad.', 'booking'),
    ('Payment received', 'Farah Nadeem paid $85. Your share $72.25 is on its way.', 'payment'),
    ('New 5-star review', 'Kamran Butt rated you 5 stars.', 'review'),
]:
    Notification.objects.create(recipient=hira.user, notification_type=typ, title=title, body=body)

print('Demo data ready.')
print('Patient (live quotes):   ayesha@demo.com / Test@1234')
print('Carer (dashboard):       hira@demo.com   / Test@1234')
print('Patient (tracking):      imran@demo.com  / Test@1234')
print('Carer (tracking):        nadia@demo.com  / Test@1234')
