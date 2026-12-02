"""
End-to-end + security test suite for HomeCuras (REST API, web views, WebSockets).

    python manage.py test homecuras.e2e_tests -v 2

Every test asserts the SECURE / CORRECT behaviour, so a failing test is a real
finding. Test ids: AUTH, PROF, REQ, BID, ACC, PAY, CHAT, REV, TRK, WS, WEB, SEC.
"""
import json
import time
from decimal import Decimal

from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.core import signing
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, TransactionTestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from accounts.models import CustomUser
from accounts.views import MOBILE_LOGIN_SALT
from care.models import Booking, CarerProfile, CareRequest, Review
from chat.models import ChatRoom, Message
from notifications.models import Notification
from payments.models import Payment

from django.conf import settings as _s
_s.PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']  # fast hashing for tests only

PW = 'Str0ng!Pass#2026'
IBAN = 'PK36MEZN0000123456789012'


# ---------------------------------------------------------------- helpers
def mk_user(email, role='receiver', name=None):
    return CustomUser.objects.create_user(email=email, password=PW, name=name or email.split('@')[0].title(),
                                          role=role, phone='+923001234567')


def mk_carer(email, verified=True, online=True, cat='nurse', lat=33.70, lng=73.04, name=None):
    u = mk_user(email, 'carer', name)
    p = CarerProfile.objects.create(
        user=u, category=cat, years_of_experience=5, location='F-8, Islamabad',
        availability_status='online' if online else 'offline', is_verified=verified,
        latitude=lat, longitude=lng, bank_account_title=u.name, bank_name='Meezan', iban=IBAN,
    )
    return u, p


def mk_request(patient, title='Wound care', cat='nurse', budget='90', lat=33.71, lng=73.03):
    return CareRequest.objects.create(
        receiver=patient, title=title, description='Need daily dressing', required_carer_type=cat,
        location='F-8', latitude=lat, longitude=lng, budget=Decimal(budget))


def mk_booking(req, carer_profile, bid='80', status='pending'):
    b = Booking.objects.create(care_request=req, carer=carer_profile, bid_amount=Decimal(bid))
    if status != 'pending':
        Booking.objects.filter(pk=b.pk).update(status=status)
        b.refresh_from_db()
    return b


def client_for(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


def pay_booking(booking):
    """Simulate the patient paying (what the checkout 'confirm' does in mock mode)."""
    from payments import services
    p = services.create_payment_for_booking(booking, booking.care_request.receiver)
    services.mark_authorized(p)
    return p


class Base(TestCase):
    def setUp(self):
        cache.clear()  # reset throttles between tests
        self.patient = mk_user('patient@t.com', 'receiver', 'Ayesha Patient')
        self.patient2 = mk_user('patient2@t.com', 'receiver', 'Bilal Patient')
        self.carer_u, self.carer = mk_carer('carer@t.com', name='Hira Carer')
        self.carer2_u, self.carer2 = mk_carer('carer2@t.com', name='Rabia Carer')
        self.admin = CustomUser.objects.create_superuser('admin@t.com', PW, name='Admin')
        self.p = client_for(self.patient)
        self.p2 = client_for(self.patient2)
        self.c = client_for(self.carer_u)
        self.c2 = client_for(self.carer2_u)


# ====================================================================== AUTH
class AuthTests(Base):
    def test_AUTH01_register_receiver_and_carer(self):
        a = APIClient()
        r = a.post('/api/accounts/register/', {'name': 'N', 'email': 'new@t.com', 'phone': '1', 'role': 'receiver',
                                               'password': PW, 'confirm_password': PW}, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        r = a.post('/api/accounts/register/', {'name': 'C', 'email': 'newc@t.com', 'phone': '1', 'role': 'carer',
                                               'password': PW, 'confirm_password': PW, 'category': 'physiotherapist',
                                               'years_of_experience': 3, 'location': 'G-9'}, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        prof = CarerProfile.objects.get(user__email='newc@t.com')
        self.assertEqual(prof.category, 'physiotherapist')
        self.assertFalse(prof.is_verified)
        self.assertFalse(prof.is_online)

    def test_AUTH02_cannot_register_as_admin(self):
        for role in ('admin', 'superuser', ''):
            r = APIClient().post('/api/accounts/register/', {'name': 'X', 'email': f'x{role}@t.com', 'phone': '1', 'role': role,
                                                            'password': PW, 'confirm_password': PW}, format='json')
            self.assertEqual(r.status_code, 400, role)
        r = APIClient().post('/api/accounts/register/', {'name': 'X', 'email': 'priv@t.com', 'role': 'receiver', 'is_staff': True,
                                                        'is_superuser': True, 'password': PW, 'confirm_password': PW}, format='json')
        self.assertEqual(r.status_code, 201)
        u = CustomUser.objects.get(email='priv@t.com')
        self.assertFalse(u.is_staff or u.is_superuser, 'mass-assignment of is_staff/is_superuser')

    def test_AUTH03_duplicate_email_and_mismatch(self):
        r = APIClient().post('/api/accounts/register/', {'name': 'D', 'email': 'patient@t.com', 'role': 'receiver',
                                                        'password': PW, 'confirm_password': PW}, format='json')
        self.assertEqual(r.status_code, 400)
        r = APIClient().post('/api/accounts/register/', {'name': 'D', 'email': 'dd@t.com', 'role': 'receiver',
                                                        'password': PW, 'confirm_password': PW + 'x'}, format='json')
        self.assertEqual(r.status_code, 400)

    def test_AUTH04_weak_passwords_rejected(self):
        for weak in ('123456', 'password', 'aaaaaa', 'qwerty'):
            r = APIClient().post('/api/accounts/register/', {'name': 'W', 'email': f'w{weak}@t.com', 'role': 'receiver',
                                                            'password': weak, 'confirm_password': weak}, format='json')
            self.assertEqual(r.status_code, 400, f'weak password "{weak}" was accepted by the API')

    def test_AUTH05_login_refresh_me(self):
        a = APIClient()
        r = a.post('/api/accounts/login/', {'email': 'patient@t.com', 'password': PW}, format='json')
        self.assertEqual(r.status_code, 200)
        access, refresh = r.data['access'], r.data['refresh']
        a.credentials(HTTP_AUTHORIZATION=f'Bearer {access}')
        self.assertEqual(a.get('/api/accounts/me/').data['email'], 'patient@t.com')
        r = APIClient().post('/api/accounts/token/refresh/', {'refresh': refresh}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertIn('access', r.data)

    def test_AUTH06_bad_credentials_and_inactive(self):
        r = APIClient().post('/api/accounts/login/', {'email': 'patient@t.com', 'password': 'nope'}, format='json')
        self.assertEqual(r.status_code, 400)
        CustomUser.objects.filter(email='patient@t.com').update(is_active=False)
        r = APIClient().post('/api/accounts/login/', {'email': 'patient@t.com', 'password': PW}, format='json')
        self.assertEqual(r.status_code, 400)

    def test_AUTH07_protected_routes_require_auth(self):
        a = APIClient()
        for url in ('/api/accounts/me/', '/api/care/requests/', '/api/care/bookings/', '/api/payments/',
                    '/api/chat/rooms/', '/api/notifications/', '/api/care/profile/me/'):
            self.assertEqual(a.get(url).status_code, 401, url)

    def test_AUTH08_tampered_and_expired_jwt_rejected(self):
        tok = str(AccessToken.for_user(self.patient))
        a = APIClient()
        a.credentials(HTTP_AUTHORIZATION='Bearer ' + tok[:-3] + 'abc')
        self.assertEqual(a.get('/api/accounts/me/').status_code, 401)
        a.credentials(HTTP_AUTHORIZATION='Bearer not.a.jwt')
        self.assertEqual(a.get('/api/accounts/me/').status_code, 401)
        # alg=none forgery
        import base64
        b = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b'=').decode()
        forged = b({'alg': 'none', 'typ': 'JWT'}) + '.' + b({'user_id': self.admin.id, 'token_type': 'access', 'exp': 9999999999}) + '.'
        a.credentials(HTTP_AUTHORIZATION='Bearer ' + forged)
        self.assertEqual(a.get('/api/accounts/me/').status_code, 401)

    def test_AUTH09_login_is_rate_limited(self):
        a = APIClient()
        codes = [a.post('/api/accounts/login/', {'email': 'patient@t.com', 'password': f'bad{i}'}, format='json').status_code
                 for i in range(60)]
        self.assertIn(429, codes, 'no throttling on repeated failed logins (brute force possible)')

    def test_AUTH10_login_throttle_is_stricter_than_global(self):
        """Brute-force protection should kick in well before 30 attempts/min."""
        a = APIClient()
        codes = [a.post('/api/accounts/login/', {'email': 'patient@t.com', 'password': f'bad{i}'}, format='json').status_code
                 for i in range(12)]
        self.assertIn(429, codes, 'login can be attempted >12 times/min from one IP')


# ====================================================================== MOBILE LOGIN LINK
class MobileLoginTests(Base):
    def _tok(self, user=None):
        return signing.dumps((user or self.patient).id, salt=MOBILE_LOGIN_SALT)

    def test_AUTH11_link_logs_in_and_redirects(self):
        c = Client()
        r = c.get(f'/accounts/mobile-login/{self._tok()}/?next=/care/dashboard/')
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r['Location'], '/care/dashboard/')
        self.assertEqual(int(c.session['_auth_user_id']), self.patient.id)

    def test_AUTH12_tampered_token_rejected(self):
        c = Client()
        r = c.get(f'/accounts/mobile-login/{self._tok()}x/')
        self.assertEqual(r.status_code, 400)
        self.assertNotIn('_auth_user_id', c.session)

    def test_AUTH13_expired_token_rejected(self):
        tok = signing.dumps(self.patient.id, salt=MOBILE_LOGIN_SALT)
        time.sleep(1)
        from unittest import mock
        with mock.patch('django.core.signing.time.time', return_value=time.time() + 120):
            r = Client().get(f'/accounts/mobile-login/{tok}/')
        self.assertEqual(r.status_code, 400)

    def test_AUTH14_token_wrong_salt_rejected(self):
        tok = signing.dumps(self.admin.id, salt='some.other.salt')
        self.assertEqual(Client().get(f'/accounts/mobile-login/{tok}/').status_code, 400)

    def test_SEC01_no_open_redirect_on_login_link(self):
        for evil in ('//evil.com', '/\\evil.com', 'https://evil.com', '///evil.com', '/%09/evil.com'):
            r = Client().get(f'/accounts/mobile-login/{self._tok()}/', {'next': evil})
            loc = r['Location']
            self.assertTrue(loc.startswith('/') and not loc.startswith('//') and '\\' not in loc and '%09' not in loc.lower(),
                            f'open redirect via next={evil!r} -> {loc!r}')

    def test_SEC02_link_endpoint_sanitises_next(self):
        r = self.p.post('/api/accounts/mobile-login-link/', {'next': '//evil.com'}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertNotIn('//evil.com', r.data['login_url'].split('?next=')[-1])
        r = self.p.post('/api/accounts/mobile-login-link/', {'next': '/payments/x/&evil=1#frag'}, format='json')
        nxt = r.data['login_url'].split('?next=')[-1]
        self.assertNotIn('&', nxt, 'next parameter is not URL-encoded (parameter injection)')

    def test_SEC03_link_requires_auth(self):
        self.assertEqual(APIClient().post('/api/accounts/mobile-login-link/', {}, format='json').status_code, 401)


# ====================================================================== PROFILES
class ProfileTests(Base):
    def test_PROF01_onboarding_ok_and_invalid_iban(self):
        a = SimpleUploadedFile('a.png', b'\x89PNG\r\n\x1a\n' + b'0' * 50, content_type='image/png')
        b = SimpleUploadedFile('b.png', b'\x89PNG\r\n\x1a\n' + b'0' * 50, content_type='image/png')
        d = SimpleUploadedFile('d.pdf', b'%PDF-1.4 x', content_type='application/pdf')
        p = SimpleUploadedFile('p.pdf', b'%PDF-1.4 x', content_type='application/pdf')
        r = self.c.post('/api/care/profile/onboarding/', {'cnic_number': '35202-1234567-1', 'bank_account_title': 'H',
                                                         'bank_name': 'M', 'iban': IBAN, 'cnic_front': a, 'cnic_back': b,
                                                         'degree': d, 'pnc_card': p}, format='multipart')
        self.assertEqual(r.status_code, 200, r.content)
        bad = self.c.post('/api/care/profile/onboarding/', {'iban': 'PK00BAD'}, format='multipart')
        self.assertEqual(bad.status_code, 400)

    def test_PROF02_receiver_cannot_onboard(self):
        self.assertEqual(self.p.post('/api/care/profile/onboarding/', {'cnic_number': '1'}, format='multipart').status_code, 403)

    def test_PROF03_availability_needs_location_to_go_online(self):
        CarerProfile.objects.filter(pk=self.carer.pk).update(availability_status='offline')
        self.assertEqual(self.c.post('/api/care/profile/availability/', {'availability_status': 'online'}, format='json').status_code, 400)
        r = self.c.post('/api/care/profile/availability/', {'availability_status': 'online', 'latitude': 33.7, 'longitude': 73.0}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.data['is_online'])
        self.assertEqual(self.c.post('/api/care/profile/availability/', {'availability_status': 'offline'}, format='json').status_code, 200)

    def test_PROF04_availability_rejects_garbage_coordinates(self):
        for lat, lng in (('nan', 'nan'), ('999', '999'), ('inf', '0')):
            r = self.c.post('/api/care/profile/availability/', {'availability_status': 'online', 'latitude': lat, 'longitude': lng}, format='json')
            self.assertEqual(r.status_code, 400, f'accepted bad coords {lat},{lng}')

    def test_SEC04_carer_cannot_self_verify_via_my_profile(self):
        CarerProfile.objects.filter(pk=self.carer.pk).update(is_verified=False)
        self.c.patch('/api/care/profile/me/', {'is_verified': 'true', 'documents_submitted': 'true'}, format='multipart')
        self.carer.refresh_from_db()
        self.assertFalse(self.carer.is_verified, 'carer can set is_verified=True on themself (skips admin verification)')
        self.assertFalse(self.carer.documents_submitted, 'carer can force documents_submitted')

    def test_SEC05_nobody_can_edit_someone_elses_carer_profile(self):
        r = self.p.patch(f'/api/care/carers/{self.carer.pk}/', {'bio': 'hacked', 'is_verified': True}, format='json')
        self.assertIn(r.status_code, (401, 403, 404, 405), f'patient edited a carer profile (HTTP {r.status_code})')
        r = self.c2.patch(f'/api/care/carers/{self.carer.pk}/', {'bio': 'hacked', 'is_verified': True}, format='json')
        self.assertIn(r.status_code, (401, 403, 404, 405), f'another carer edited this carer profile (HTTP {r.status_code})')
        self.carer.refresh_from_db()
        self.assertNotEqual(self.carer.bio, 'hacked')

    def test_SEC06_anonymous_cannot_edit_carer_profile(self):
        r = APIClient().patch(f'/api/care/carers/{self.carer.pk}/', {'bio': 'x'}, format='json')
        self.assertIn(r.status_code, (401, 403, 405))
        self.carer.refresh_from_db()
        self.assertNotEqual(self.carer.bio, 'x')

    def test_SEC07_public_carer_list_hides_precise_location(self):
        data = APIClient().get('/api/care/carers/').data
        rows = data['results'] if isinstance(data, dict) else data
        for row in rows:
            self.assertNotIn('latitude', row, 'precise carer latitude exposed to anonymous users')
            self.assertNotIn('longitude', row, 'precise carer longitude exposed to anonymous users')
        d = APIClient().get(f'/api/care/carers/{self.carer.pk}/').data
        self.assertNotIn('latitude', d)

    def test_SEC08_public_carer_data_has_no_private_fields(self):
        d = json.dumps(APIClient().get('/api/care/carers/').data)
        for secret in ('cnic', 'iban', 'bank_', IBAN, 'carer@t.com', '+923001234567'):
            self.assertNotIn(secret, d, f'public carer listing leaks "{secret}"')

    def test_SEC09_other_users_cannot_read_my_private_profile(self):
        r = self.c.get('/api/care/profile/me/')
        self.assertEqual(r.status_code, 200)
        r = self.p.get('/api/care/profile/me/')
        self.assertIn(r.status_code, (200, 403))
        if r.status_code == 200:
            self.assertNotEqual(r.data.get('iban'), IBAN)

    def test_SEC10_onboarding_rejects_dangerous_uploads(self):
        evil = SimpleUploadedFile('x.html', b'<script>alert(1)</script>', content_type='text/html')
        svg = SimpleUploadedFile('x.svg', b'<svg onload=alert(1)>', content_type='image/svg+xml')
        r = self.c.post('/api/care/profile/onboarding/', {'degree': evil, 'cnic_front': svg}, format='multipart')
        self.assertEqual(r.status_code, 400, 'HTML/SVG upload accepted as a credential document')

    def test_SEC11_onboarding_rejects_oversized_upload(self):
        big = SimpleUploadedFile('big.pdf', b'%PDF' + b'0' * (12 * 1024 * 1024), content_type='application/pdf')
        r = self.c.post('/api/care/profile/onboarding/', {'degree': big}, format='multipart')
        self.assertEqual(r.status_code, 400, '12 MB upload accepted (no size limit)')


# ====================================================================== REQUESTS
class RequestTests(Base):
    def _create(self, client, **kw):
        body = {'title': 'T', 'description': 'D', 'required_carer_type': 'nurse', 'location': 'F-8',
                'latitude': 33.7, 'longitude': 73.0, 'budget': '50'}
        body.update(kw)
        return client.post('/api/care/requests/', body, format='json')

    def test_REQ01_receiver_creates_and_lists(self):
        r = self._create(self.p)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.data['status'], 'open')
        self.assertEqual(self.p.get('/api/care/requests/').data['count'], 1)
        self.assertEqual(self.p2.get('/api/care/requests/').data['count'], 0)

    def test_REQ02_carer_cannot_create(self):
        self.assertEqual(self._create(self.c).status_code, 403)

    def test_REQ03_one_active_request_rule(self):
        self.assertEqual(self._create(self.p).status_code, 201)
        self.assertEqual(self._create(self.p).status_code, 400)

    def test_REQ04_location_required(self):
        r = self.p.post('/api/care/requests/', {'title': 'T', 'description': 'D', 'required_carer_type': 'nurse', 'location': 'x'}, format='json')
        self.assertEqual(r.status_code, 400)

    def test_REQ05_cannot_set_status_or_owner_on_create(self):
        r = self._create(self.p, status='completed', receiver=self.patient2.id)
        self.assertEqual(r.status_code, 201)
        req = CareRequest.objects.get(pk=r.data['id'])
        self.assertEqual(req.status, 'open')
        self.assertEqual(req.receiver_id, self.patient.id)

    def test_REQ06_invalid_values_rejected(self):
        self.assertEqual(self._create(self.p, budget='-50').status_code, 400, 'negative budget accepted')
        cache.clear()
        self.assertEqual(self._create(self.p, latitude=999, longitude=999).status_code, 400, 'out-of-range coordinates accepted')
        cache.clear()
        self.assertEqual(self._create(self.p, required_carer_type='wizard').status_code, 400)

    def test_REQ07_cancel_only_open_and_only_owner(self):
        req = mk_request(self.patient)
        self.assertEqual(self.p2.post(f'/api/care/requests/{req.id}/cancel/').status_code, 404)
        self.assertEqual(self.c.post(f'/api/care/requests/{req.id}/cancel/').status_code, 404)
        mk_booking(req, self.carer)
        self.assertEqual(self.p.post(f'/api/care/requests/{req.id}/cancel/').status_code, 200)
        req.refresh_from_db()
        self.assertEqual(req.status, 'cancelled')
        self.assertEqual(Booking.objects.get(care_request=req).status, 'cancelled')
        # can now post a new one
        self.assertEqual(self._create(self.p).status_code, 201)

    def test_REQ08_cannot_cancel_after_accept(self):
        req = mk_request(self.patient)
        b = mk_booking(req, self.carer)
        self.p.patch(f'/api/care/bookings/{b.id}/', {'status': 'accepted'}, format='json')
        self.assertEqual(self.p.post(f'/api/care/requests/{req.id}/cancel/').status_code, 400)

    def test_SEC12_other_receiver_cannot_view_my_request(self):
        req = mk_request(self.patient)
        self.assertIn(self.p2.get(f'/api/care/requests/{req.id}/').status_code, (403, 404))
        self.assertEqual(self.p.get(f'/api/care/requests/{req.id}/').status_code, 200)

    def test_SEC13_matched_carers_only_for_owner(self):
        req = mk_request(self.patient)
        self.assertEqual(self.p2.get(f'/api/care/requests/{req.id}/matched-carers/').status_code, 404)
        self.assertEqual(self.c.get(f'/api/care/requests/{req.id}/matched-carers/').status_code, 404)

    def test_SEC14_carer_feed_scoped_to_own_category_and_open_only(self):
        mk_request(self.patient, cat='nurse')
        mk_request(self.patient2, cat='doctor')
        ids = [r['required_carer_type'] for r in self.c.get('/api/care/requests/').data['results']]
        self.assertEqual(ids, ['nurse'])

    def test_SEC15_carer_cannot_read_arbitrary_requests_by_id(self):
        """Carers should only read requests they can legitimately quote on (open +
        their category) or ones they already have a booking on."""
        other_cat = mk_request(self.patient2, cat='doctor')
        r = self.c.get(f'/api/care/requests/{other_cat.id}/')
        self.assertIn(r.status_code, (403, 404), 'carer can read patients\' private requests of another category')
        done = mk_request(self.patient, cat='nurse')
        CareRequest.objects.filter(pk=done.pk).update(status='completed')
        self.assertIn(self.c.get(f'/api/care/requests/{done.id}/').status_code, (403, 404),
                      'carer can read completed requests they have no booking on')

    def test_SEC16_unverified_carer_cannot_see_patient_requests(self):
        u, p = mk_carer('unv@t.com', verified=False)
        mk_request(self.patient)
        r = client_for(u).get('/api/care/requests/')
        self.assertEqual(r.data['count'], 0, 'unverified carer sees patients\' addresses and details')

    def test_SEC17_request_text_is_stored_verbatim_and_escaped_by_templates(self):
        """The API stores raw text (that's normal) — the HTML pages must escape it."""
        xss = '<img src=x onerror=alert(1)>'
        req = mk_request(self.patient, title=xss)
        c = Client()
        c.force_login(self.patient)
        html = c.get(f'/care/request/{req.id}/').content.decode()
        self.assertNotIn(xss, html)
        c.force_login(self.carer_u)
        html = c.get('/care/dashboard/carer/').content.decode()
        self.assertNotIn(xss, html)


# ====================================================================== BIDS & BOOKINGS
class BidTests(Base):
    def setUp(self):
        super().setUp()
        self.req = mk_request(self.patient)

    def _bid(self, client, amount='75', req=None):
        return client.post(f'/api/care/requests/{(req or self.req).id}/bid/', {'bid_amount': amount}, format='json')

    def test_BID01_verified_carer_can_bid_with_distance(self):
        r = self._bid(self.c)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(Decimal(str(r.data['bid_amount'])), Decimal('75'))
        self.assertIsNotNone(r.data['distance_km'])

    def test_BID02_unverified_carer_blocked(self):
        u, p = mk_carer('u2@t.com', verified=False)
        self.assertEqual(self._bid(client_for(u)).status_code, 403)

    def test_BID03_receiver_cannot_bid(self):
        self.assertEqual(self._bid(self.p).status_code, 403)

    def test_BID04_busy_carer_cannot_bid(self):
        other = mk_request(self.patient2)
        b = mk_booking(other, self.carer, status='accepted')
        self.assertEqual(self._bid(self.c).status_code, 400)

    def test_BID05_bad_amounts_rejected(self):
        for bad in ('0', '-5', 'abc', '', 'nan', 'inf', '1e999', '99999999999', '0.001'):
            cache.clear()
            r = self._bid(self.c, bad)
            self.assertIn(r.status_code, (400,), f'bid_amount={bad!r} -> HTTP {r.status_code}')

    def test_BID06_cannot_bid_on_closed_request(self):
        for st in ('cancelled', 'completed', 'in_progress'):
            req = mk_request(CustomUser.objects.create_user(f'z{st}@t.com', PW, name='z', role='receiver'))
            CareRequest.objects.filter(pk=req.pk).update(status=st)
            r = self._bid(self.c, req=req)
            self.assertEqual(r.status_code, 400, f'quote accepted on a {st} request (HTTP {r.status_code})')
            cache.clear()

    def test_BID07_cannot_bid_on_other_category(self):
        doc = mk_request(self.patient2, cat='doctor')
        self.assertIn(self._bid(self.c, req=doc).status_code, (400, 403, 404), 'nurse can quote on a doctor request')

    def test_BID08_cannot_rebid_after_accept_or_reject(self):
        b = mk_booking(self.req, self.carer, '80')
        self.p.patch(f'/api/care/bookings/{b.id}/', {'status': 'accepted'}, format='json')
        r = self._bid(self.c, '1')
        b.refresh_from_db()
        self.assertEqual(b.status, 'accepted', 'carer reset an ACCEPTED booking back to pending by re-bidding')
        self.assertEqual(b.bid_amount, Decimal('80.00'), 'carer changed the agreed price after acceptance')

    def test_BID09_rejected_quote_cannot_be_resurrected(self):
        b = mk_booking(self.req, self.carer, '80')
        self.p.patch(f'/api/care/bookings/{b.id}/', {'status': 'rejected'}, format='json')
        self._bid(self.c, '70')
        b.refresh_from_db()
        self.assertEqual(b.status, 'rejected', 'a declined carer can re-open their declined quote')

    def test_BID10_requote_while_pending_updates_price(self):
        self._bid(self.c, '80')
        r = self._bid(self.c, '60')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Booking.objects.get(care_request=self.req, carer=self.carer).bid_amount, Decimal('60.00'))

    def test_BID11_two_carers_each_get_quote_notifications(self):
        self._bid(self.c, '80')
        self._bid(self.c2, '70')
        self.assertEqual(Booking.objects.filter(care_request=self.req).count(), 2)
        self.assertTrue(Notification.objects.filter(recipient=self.patient).count() >= 2)


class AcceptCompleteTests(Base):
    def setUp(self):
        super().setUp()
        self.req = mk_request(self.patient)
        self.b1 = mk_booking(self.req, self.carer, '80')
        self.b2 = mk_booking(self.req, self.carer2, '70')

    def _set(self, client, booking, status):
        return client.patch(f'/api/care/bookings/{booking.id}/', {'status': status}, format='json')

    def test_ACC01_carer_cannot_accept_own_quote(self):
        self.assertEqual(self._set(self.c, self.b1, 'accepted').status_code, 400)
        self.assertEqual(self._set(self.c, self.b1, 'completed').status_code, 400)

    def test_ACC02_other_receiver_cannot_touch_my_booking(self):
        self.assertEqual(self._set(self.p2, self.b1, 'accepted').status_code, 404)
        self.assertEqual(self._set(self.c2, self.b1, 'cancelled').status_code, 404)

    def test_ACC03_accept_sets_request_in_progress_and_creates_payment(self):
        r = self._set(self.p, self.b1, 'accepted')
        self.assertEqual(r.status_code, 200)
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, 'in_progress')
        self.assertTrue(Payment.objects.filter(booking=self.b1, status='requires_payment').exists())

    def test_ACC04_cannot_accept_a_second_quote(self):
        self._set(self.p, self.b1, 'accepted')
        r = self._set(self.p, self.b2, 'accepted')
        self.assertEqual(r.status_code, 400, 'two quotes can be accepted for one request')

    def test_ACC05_other_pending_quotes_closed_on_accept(self):
        self._set(self.p, self.b1, 'accepted')
        self.b2.refresh_from_db()
        self.assertNotEqual(self.b2.status, 'pending', 'losing quotes stay pending forever after another is accepted')

    def test_ACC06_cannot_accept_quote_on_cancelled_request(self):
        self.p.post(f'/api/care/requests/{self.req.id}/cancel/')
        self.b1.refresh_from_db()
        self.assertEqual(self._set(self.p, self.b1, 'accepted').status_code, 400)

    def test_ACC07_carer_with_active_job_cannot_be_accepted_elsewhere(self):
        self._set(self.p, self.b1, 'accepted')
        req2 = mk_request(self.patient2)
        b = mk_booking(req2, self.carer, '60')
        r = self._set(self.p2, b, 'accepted')
        self.assertEqual(r.status_code, 400, 'one carer accepted for two simultaneous jobs')

    def test_ACC08_cannot_complete_before_payment(self):
        self._set(self.p, self.b1, 'accepted')
        r = self._set(self.p, self.b1, 'completed')
        self.assertEqual(r.status_code, 400, 'booking completed with NO payment (carer payout ledger created from nothing)')
        self.assertFalse(Payment.objects.filter(booking=self.b1, status='succeeded').exists())

    def test_ACC09_full_happy_path_with_85_15_split(self):
        self._set(self.p, self.b1, 'accepted')
        pay_booking(self.b1)
        r = self._set(self.p, self.b1, 'completed')
        self.assertEqual(r.status_code, 200)
        pay = Payment.objects.get(booking=self.b1)
        self.assertEqual(pay.status, 'succeeded')
        self.assertEqual(pay.platform_fee, Decimal('12.00'))
        self.assertEqual(pay.carer_payout, Decimal('68.00'))
        self.assertEqual(pay.amount, pay.platform_fee + pay.carer_payout)
        types = sorted(pay.transactions.values_list('transaction_type', flat=True))
        for t in ('capture', 'fee', 'payout'):
            self.assertIn(t, types)
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, 'completed')
        self.assertFalse(CarerProfile.objects.get(pk=self.carer.pk).has_active_booking)

    def test_ACC10_double_complete_is_idempotent(self):
        self._set(self.p, self.b1, 'accepted')
        pay_booking(self.b1)
        self._set(self.p, self.b1, 'completed')
        self.assertEqual(self._set(self.p, self.b1, 'completed').status_code, 400)
        self.assertEqual(Payment.objects.get(booking=self.b1).transactions.filter(transaction_type='payout').count(), 1)

    def test_ACC11_receiver_can_decline_and_carer_withdraw(self):
        self.assertEqual(self._set(self.p, self.b1, 'rejected').status_code, 200)
        self.assertEqual(self._set(self.c2, self.b2, 'cancelled').status_code, 200)

    def test_ACC12_status_cannot_be_forged_on_other_fields(self):
        r = self.c.patch(f'/api/care/bookings/{self.b1.id}/', {'status': 'cancelled', 'bid_amount': '1', 'carer': self.carer2.id}, format='json')
        self.b1.refresh_from_db()
        self.assertEqual(self.b1.bid_amount, Decimal('80.00'))
        self.assertEqual(self.b1.carer_id, self.carer.id)

    def test_ACC13_there_is_a_way_to_cancel_an_accepted_booking(self):
        """FLOW GAP: once accepted, neither side can back out (no-show carer, patient
        who paid but carer vanished). Expect at least one party to be able to cancel."""
        self._set(self.p, self.b1, 'accepted')
        pay_booking(self.b1)
        r1 = self._set(self.p, self.b1, 'cancelled')
        r2 = self._set(self.c, self.b1, 'cancelled')
        self.assertTrue(r1.status_code == 200 or r2.status_code == 200,
                        'no cancel/refund path for an accepted+paid booking (patient and carer are stuck)')

    def test_ACC14_booking_lists_are_isolated(self):
        self.assertEqual(self.p.get('/api/care/bookings/').data['count'], 2)
        self.assertEqual(self.p2.get('/api/care/bookings/').data['count'], 0)
        self.assertEqual(self.c.get('/api/care/bookings/').data['count'], 1)

    def test_ACC15_pending_booking_cannot_be_paid(self):
        """FLOW GAP: checkout page should only work for ACCEPTED quotes."""
        c = Client()
        c.force_login(self.patient)
        r = c.get(f'/payments/booking/{self.b1.id}/checkout/')
        self.assertNotEqual(r.status_code, 200, 'checkout open for a quote that was never accepted')
        self.assertFalse(Payment.objects.filter(booking=self.b1).exists())

    def test_ACC16_rejected_or_cancelled_booking_cannot_be_paid(self):
        self._set(self.p, self.b1, 'rejected')
        c = Client()
        c.force_login(self.patient)
        r = c.get(f'/payments/booking/{self.b1.id}/checkout/')
        self.assertNotEqual(r.status_code, 200)


# ====================================================================== PAYMENTS
class PaymentTests(Base):
    def setUp(self):
        super().setUp()
        self.req = mk_request(self.patient)
        self.b = mk_booking(self.req, self.carer, '80')
        self.p.patch(f'/api/care/bookings/{self.b.id}/', {'status': 'accepted'}, format='json')
        self.pay = Payment.objects.get(booking=self.b)

    def test_PAY01_checkout_page_owner_only(self):
        c = Client()
        c.force_login(self.patient2)
        self.assertEqual(c.get(f'/payments/booking/{self.b.id}/checkout/').status_code, 302)
        c.force_login(self.carer_u)
        self.assertEqual(c.get(f'/payments/booking/{self.b.id}/checkout/').status_code, 302)
        c.force_login(self.patient)
        self.assertEqual(c.get(f'/payments/booking/{self.b.id}/checkout/').status_code, 200)
        self.assertEqual(Client().get(f'/payments/booking/{self.b.id}/checkout/').status_code, 302)

    def test_PAY02_confirm_unlocks_tracking_and_is_idempotent(self):
        c = Client()
        c.force_login(self.patient)
        self.assertEqual(c.post(f'/payments/{self.pay.id}/confirm/').status_code, 302)
        self.pay.refresh_from_db()
        self.assertEqual(self.pay.status, 'requires_capture')
        c.post(f'/payments/{self.pay.id}/confirm/')
        self.assertEqual(Payment.objects.get(pk=self.pay.pk).status, 'requires_capture')
        self.assertTrue(Booking.objects.get(pk=self.b.pk).is_paid)

    def test_PAY03_cannot_confirm_someone_elses_payment(self):
        c = Client()
        c.force_login(self.patient2)
        self.assertEqual(c.post(f'/payments/{self.pay.id}/confirm/').status_code, 404)
        c.force_login(self.carer_u)
        self.assertEqual(c.post(f'/payments/{self.pay.id}/confirm/').status_code, 404)
        self.assertEqual(Payment.objects.get(pk=self.pay.pk).status, 'requires_payment')

    def test_PAY04_confirm_requires_post_and_csrf(self):
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.patient)
        self.assertEqual(c.post(f'/payments/{self.pay.id}/confirm/').status_code, 403)
        self.assertEqual(Client().get(f'/payments/{self.pay.id}/confirm/').status_code in (302, 405), True)

    def test_PAY05_payment_api_isolation(self):
        self.assertEqual(self.p.get(f'/api/payments/{self.pay.id}/').status_code, 200)
        self.assertEqual(self.p2.get(f'/api/payments/{self.pay.id}/').status_code, 404)
        self.assertEqual(self.c.get(f'/api/payments/{self.pay.id}/').status_code, 404)
        self.assertEqual(self.p2.get('/api/payments/').data['count'], 0)
        self.assertEqual(self.c.get('/api/payments/').data['count'], 1)

    def test_PAY06_create_intent_owner_only(self):
        self.assertEqual(self.p2.post('/api/payments/create-intent/', {'booking_id': self.b.id}, format='json').status_code, 403)
        self.assertEqual(self.c.post('/api/payments/create-intent/', {'booking_id': self.b.id}, format='json').status_code, 403)
        self.assertEqual(self.p.post('/api/payments/create-intent/', {'booking_id': self.b.id}, format='json').status_code, 201)

    def test_PAY07_carer_sees_payout_not_client_secret(self):
        d = self.c.get(f'/api/payments/{self.pay.id}/')
        self.assertEqual(d.status_code, 404)
        lst = self.c.get('/api/payments/').data['results'][0]
        self.assertNotIn('stripe_client_secret', lst, "carer is shown the patient's payment client secret")
        self.assertNotIn('stripe_payment_intent_id', lst)

    def test_SEC18_stripe_webhook_rejects_unsigned_events(self):
        self.pay.stripe_payment_intent_id = 'pi_target'
        self.pay.save()
        body = json.dumps({'type': 'payment_intent.succeeded', 'data': {'object': {'id': 'pi_target'}}})
        r = APIClient().post('/api/payments/webhook/', body, content_type='application/json')
        self.pay.refresh_from_db()
        self.assertEqual(self.pay.status, 'requires_payment', 'unsigned Stripe webhook changed payment status (anyone can mark an order paid)')
        self.assertEqual(r.status_code, 400)

    def test_SEC19_safepay_webhook_rejects_unsigned_events(self):
        self.pay.provider_reference = 'track_target'
        self.pay.save()
        body = json.dumps({'type': 'payment.succeeded', 'data': {'tracker': 'track_target'}})
        r = APIClient().post('/api/payments/webhook/safepay/', body, content_type='application/json')
        self.pay.refresh_from_db()
        self.assertEqual(self.pay.status, 'requires_payment', 'unsigned Safepay webhook marked a payment as paid')
        self.assertEqual(r.status_code, 400)

    def test_SEC20_confirm_endpoint_cannot_be_used_to_skip_real_payment(self):
        """In a real-money provider mode the confirm button must not just flip the flag.
        (Mock mode is exempt — that is its purpose.)"""
        from payments import services
        import inspect
        src = inspect.getsource(__import__('payments.views', fromlist=['x']).ConfirmPaymentView.post)
        self.assertTrue('MOCK' in src or 'provider' in src.lower() or 'verify' in src.lower(),
                        'ConfirmPaymentView calls mark_authorized() unconditionally: with Stripe/Safepay a patient can POST to it and unlock tracking / completion without paying')

    def test_SEC21_safepay_return_uses_server_side_tracker(self):
        import inspect
        from payments.views import SafepayReturnView
        src = inspect.getsource(SafepayReturnView.get)
        self.assertNotIn("request.GET.get('tracker'", src,
                         'Safepay return trusts a client-supplied ?tracker= (can reference someone else\'s paid session)')

    def test_PAY08_history_pages_load_and_are_role_scoped(self):
        c = Client()
        c.force_login(self.patient)
        self.assertEqual(c.get('/payments/history/').status_code, 200)
        c.force_login(self.carer_u)
        self.assertEqual(c.get('/payments/history/').status_code, 200)
        self.assertEqual(Client().get('/payments/history/').status_code, 302)


# ====================================================================== CHAT / NOTIFICATIONS
class ChatTests(Base):
    def setUp(self):
        super().setUp()
        self.req = mk_request(self.patient)
        self.b = mk_booking(self.req, self.carer, '80', status='accepted')
        CareRequest.objects.filter(pk=self.req.pk).update(status='in_progress')

    def test_CHAT01_start_room_and_exchange_messages_via_rest(self):
        r = self.p.post('/api/chat/rooms/start/', {'booking_id': self.b.id}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        rid = r.data['id']
        self.assertEqual(self.c.post(f'/api/chat/rooms/{rid}/messages/', {'content': 'hello'}, format='json').status_code, 201)
        self.assertEqual(self.p.get(f'/api/chat/rooms/{rid}/messages/').data['count'], 1)

    def test_CHAT02_outsiders_blocked(self):
        rid = self.p.post('/api/chat/rooms/start/', {'booking_id': self.b.id}, format='json').data['id']
        self.assertEqual(self.p2.post('/api/chat/rooms/start/', {'booking_id': self.b.id}, format='json').status_code, 403)
        self.assertEqual(self.c2.post('/api/chat/rooms/start/', {'booking_id': self.b.id}, format='json').status_code, 403)
        self.assertEqual(self.p2.get(f'/api/chat/rooms/{rid}/messages/').data['count'], 0)
        self.assertEqual(self.p2.post(f'/api/chat/rooms/{rid}/messages/', {'content': 'x'}, format='json').status_code, 404)
        self.assertEqual(self.p2.get('/api/chat/rooms/').data['count'], 0)
        c = Client()
        c.force_login(self.patient2)
        self.assertEqual(c.get(f'/chat/{rid}/').status_code, 302)
        self.assertEqual(c.get(f'/chat/start/{self.b.id}/').status_code, 302)

    def test_CHAT03_cannot_spoof_sender_or_room(self):
        rid = self.p.post('/api/chat/rooms/start/', {'booking_id': self.b.id}, format='json').data['id']
        other = ChatRoom.objects.create(booking=mk_booking(mk_request(self.patient2), self.carer2))
        r = self.c.post(f'/api/chat/rooms/{rid}/messages/', {'content': 'hi', 'sender': self.patient.id, 'room': other.id}, format='json')
        m = Message.objects.get(pk=r.data['id'])
        self.assertEqual(m.sender_id, self.carer_u.id)
        self.assertEqual(m.room_id, rid)

    def test_CHAT04_message_length_is_limited(self):
        rid = self.p.post('/api/chat/rooms/start/', {'booking_id': self.b.id}, format='json').data['id']
        r = self.c.post(f'/api/chat/rooms/{rid}/messages/', {'content': 'A' * 200000}, format='json')
        self.assertEqual(r.status_code, 400, '200 KB chat message accepted (no length limit)')

    def test_CHAT05_empty_message_rejected(self):
        rid = self.p.post('/api/chat/rooms/start/', {'booking_id': self.b.id}, format='json').data['id']
        self.assertEqual(self.c.post(f'/api/chat/rooms/{rid}/messages/', {'content': '   '}, format='json').status_code, 400)

    def test_CHAT06_chat_closed_for_rejected_and_cancelled_bookings(self):
        """Chat before acceptance is a deliberate feature (negotiation); it must stop once a quote is dead."""
        req2 = mk_request(self.patient2)
        pend = mk_booking(req2, self.carer2, '50')
        self.assertEqual(self.c2.post('/api/chat/rooms/start/', {'booking_id': pend.id}, format='json').status_code, 200)
        for st in ('rejected', 'cancelled'):
            pend.status = st
            pend.save()
            r = self.c2.post('/api/chat/rooms/start/', {'booking_id': pend.id}, format='json')
            self.assertEqual(r.status_code, 400, st)

    def test_NOTIF01_notifications_isolated_and_countable(self):
        self.assertTrue(self.p.get('/api/notifications/unread-count/').data['unread'] >= 0)
        n = Notification.objects.create(recipient=self.patient, title='t', body='b')
        self.assertEqual(self.p2.post(f'/api/notifications/{n.id}/read/').data['updated'], 0)
        n.refresh_from_db()
        self.assertFalse(n.is_read)
        self.assertEqual(self.p.post(f'/api/notifications/{n.id}/read/').data['updated'], 1)
        self.p.post('/api/notifications/read-all/')
        self.assertEqual(self.p.get('/api/notifications/unread-count/').data['unread'], 0)
        self.assertEqual(self.p2.get('/api/notifications/').data['count'], Notification.objects.filter(recipient=self.patient2).count())

    def test_NOTIF02_web_notification_pages(self):
        c = Client()
        c.force_login(self.patient)
        self.assertEqual(c.get('/notifications/').status_code, 200)
        self.assertEqual(Client().get('/notifications/').status_code, 302)


# ====================================================================== REVIEWS
class ReviewTests(Base):
    def setUp(self):
        super().setUp()
        self.req = mk_request(self.patient)
        self.b = mk_booking(self.req, self.carer, '80')

    def _complete(self):
        self.p.patch(f'/api/care/bookings/{self.b.id}/', {'status': 'accepted'}, format='json')
        pay_booking(self.b)
        self.p.patch(f'/api/care/bookings/{self.b.id}/', {'status': 'completed'}, format='json')

    def _review(self, client, rating=5):
        return client.post(f'/api/care/carers/{self.carer.pk}/reviews/', {'carer': self.carer.pk, 'rating': rating, 'comment': 'ok'}, format='json')

    def test_REV01_review_after_completed_job(self):
        self._complete()
        self.assertEqual(self._review(self.p).status_code, 201)
        self.assertEqual(self.carer.reviews.count(), 1)

    def test_REV02_cannot_review_without_completed_job(self):
        r = self._review(self.p2)
        self.assertEqual(r.status_code, 403 if r.status_code != 201 else 201, '')
        self.assertNotEqual(r.status_code, 201, 'a patient who never used this carer can post a review (fake reviews)')

    def test_REV03_carer_cannot_review_anyone(self):
        r = self._review(self.c)
        self.assertNotEqual(r.status_code, 201, 'a carer can review (self-review / competitor sabotage)')
        r = self._review(self.c2)
        self.assertNotEqual(r.status_code, 201)

    def test_REV04_duplicate_review_is_a_clean_400_not_500(self):
        self._complete()
        self._review(self.p)
        try:
            r = self._review(self.p)
        except Exception as e:  # unhandled IntegrityError
            self.fail(f'duplicate review crashed the server: {type(e).__name__}')
        self.assertEqual(r.status_code, 400)

    def test_REV05_rating_range_enforced(self):
        self._complete()
        for bad in (0, 6, -1, 'x', 99999):
            cache.clear()
            r = self._review(self.p, bad)
            self.assertEqual(r.status_code, 400, bad)

    def test_REV06_web_review_requires_completed_job(self):
        c = Client()
        c.force_login(self.patient2)
        c.post(f'/care/carers/{self.carer.pk}/review/', {'rating': 1, 'comment': 'spam'})
        self.assertEqual(Review.objects.filter(carer=self.carer).count(), 0, 'web form lets anyone review any carer')

    def test_REV07_review_listing_does_not_expose_emails(self):
        self._complete()
        self._review(self.p)
        body = json.dumps(APIClient().get(f'/api/care/carers/{self.carer.pk}/reviews/').data) if False else json.dumps(self.p.get(f'/api/care/carers/{self.carer.pk}/reviews/').data)
        self.assertNotIn('patient@t.com', body)


# ====================================================================== TRACKING (web)
class TrackingWebTests(Base):
    def setUp(self):
        super().setUp()
        self.req = mk_request(self.patient)
        self.b = mk_booking(self.req, self.carer, '80', status='accepted')
        CareRequest.objects.filter(pk=self.req.pk).update(status='in_progress')

    def test_TRK01_unauth_redirects_and_outsiders_denied(self):
        self.assertEqual(Client().get(f'/care/booking/{self.b.id}/track/').status_code, 302)
        c = Client()
        c.force_login(self.patient2)
        self.assertEqual(c.get(f'/care/booking/{self.b.id}/track/').status_code, 302)
        c.force_login(self.carer2_u)
        self.assertEqual(c.get(f'/care/booking/{self.b.id}/track/').status_code, 302)

    def test_TRK02_unpaid_redirected_to_checkout_paid_allowed(self):
        c = Client()
        c.force_login(self.patient)
        r = c.get(f'/care/booking/{self.b.id}/track/')
        self.assertEqual(r.status_code, 302)
        self.assertIn('checkout', r['Location'])
        pay_booking(self.b)
        self.assertEqual(c.get(f'/care/booking/{self.b.id}/track/').status_code, 200)
        c.force_login(self.carer_u)
        self.assertEqual(c.get(f'/care/booking/{self.b.id}/track/').status_code, 200)


# ====================================================================== WEB VIEWS
class WebTests(Base):
    def test_WEB01_pages_render_for_each_role(self):
        c = Client()
        c.force_login(self.patient)
        for url in ('/care/dashboard/receiver/', '/care/request/create/', '/care/carers/', '/chat/', '/notifications/', '/payments/history/'):
            self.assertIn(c.get(url).status_code, (200,), url)
        c.force_login(self.carer_u)
        for url in ('/care/dashboard/carer/', '/care/onboarding/', '/care/profile/setup/', '/chat/', '/notifications/', '/payments/history/'):
            self.assertEqual(c.get(url).status_code, 200, url)

    def test_WEB02_role_separation(self):
        c = Client()
        c.force_login(self.patient)
        self.assertEqual(c.get('/care/dashboard/carer/').status_code, 302)
        self.assertEqual(c.get('/care/onboarding/').status_code, 302)
        c.force_login(self.carer_u)
        self.assertEqual(c.get('/care/dashboard/receiver/').status_code, 302)
        self.assertEqual(c.get('/care/request/create/').status_code, 302)

    def test_WEB03_anonymous_redirected_to_login(self):
        for url in ('/care/dashboard/', '/care/dashboard/receiver/', '/care/dashboard/carer/', '/chat/', '/payments/history/'):
            r = Client().get(url)
            self.assertEqual(r.status_code, 302, url)
            self.assertIn('login', r['Location'])

    def test_WEB04_register_login_logout_flow(self):
        c = Client()
        r = c.post('/accounts/register/', {'name': 'W', 'email': 'web@t.com', 'phone': '1', 'role': 'receiver',
                                           'password1': PW, 'password2': PW, 'password': PW, 'confirm_password': PW})
        self.assertIn(r.status_code, (200, 302))
        c2 = Client()
        r = c2.post('/accounts/login/', {'username': 'patient@t.com', 'password': PW})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(c2.post('/accounts/logout/').status_code, 302)
        self.assertEqual(c2.get('/care/dashboard/').status_code, 302)

    def test_WEB05_logout_is_post_only(self):
        c = Client()
        c.force_login(self.patient)
        self.assertEqual(c.get('/accounts/logout/').status_code, 405)

    def test_WEB06_csrf_enforced_on_state_changing_web_posts(self):
        req = mk_request(self.patient)
        b = mk_booking(req, self.carer)
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.patient)
        self.assertEqual(c.post(f'/care/booking/{b.id}/update/', {'status': 'accepted'}).status_code, 403)
        self.assertEqual(c.post(f'/care/request/{req.id}/cancel/').status_code, 403)

    def test_WEB07_web_status_update_idor(self):
        req = mk_request(self.patient)
        b = mk_booking(req, self.carer)
        c = Client()
        c.force_login(self.patient2)
        c.post(f'/care/booking/{b.id}/update/', {'status': 'accepted'})
        self.assertEqual(Booking.objects.get(pk=b.pk).status, 'pending')
        c.force_login(self.carer2_u)
        c.post(f'/care/booking/{b.id}/update/', {'status': 'cancelled'})
        self.assertEqual(Booking.objects.get(pk=b.pk).status, 'pending')

    def test_WEB08_web_bid_rules_match_api(self):
        req = mk_request(self.patient)
        CareRequest.objects.filter(pk=req.pk).update(status='cancelled')
        c = Client()
        c.force_login(self.carer_u)
        c.post(f'/care/request/{req.id}/bid/', {'bid_amount': '50'})
        self.assertFalse(Booking.objects.filter(care_request=req).exists(), 'web form accepts a quote on a cancelled request')

    def test_WEB09_web_accept_enforces_same_rules_as_api(self):
        req = mk_request(self.patient)
        b1 = mk_booking(req, self.carer)
        b2 = mk_booking(req, self.carer2)
        c = Client()
        c.force_login(self.patient)
        c.post(f'/care/booking/{b1.id}/update/', {'status': 'accepted'})
        c.post(f'/care/booking/{b2.id}/update/', {'status': 'accepted'})
        self.assertEqual(Booking.objects.filter(care_request=req, status='accepted').count(), 1, 'web view allows two accepted quotes')

    def test_WEB10_web_complete_requires_payment(self):
        req = mk_request(self.patient)
        b = mk_booking(req, self.carer, status='accepted')
        c = Client()
        c.force_login(self.patient)
        c.post(f'/care/booking/{b.id}/update/', {'status': 'completed'})
        self.assertNotEqual(Booking.objects.get(pk=b.pk).status, 'completed', 'web view completes an unpaid booking')

    def test_WEB11_carer_list_is_public_but_hides_contacts(self):
        html = Client().get('/care/carers/').content.decode()
        self.assertNotIn('carer@t.com', html)
        self.assertNotIn('+923001234567', html)
        pid = self.carer.pk
        html = Client().get(f'/care/carers/{pid}/').content.decode()
        self.assertNotIn('carer@t.com', html)

    def test_WEB12_carer_profile_page_does_not_leak_documents(self):
        CarerProfile.objects.filter(pk=self.carer.pk).update(cnic_number='35202-1111111-1')
        html = Client().get(f'/care/carers/{self.carer.pk}/').content.decode()
        self.assertNotIn('35202-1111111-1', html)
        self.assertNotIn(IBAN, html)

    def test_WEB13_unverified_carer_dashboard_hides_open_requests(self):
        u, p = mk_carer('unv3@t.com', verified=False)
        req = mk_request(self.patient, title='SECRET-TITLE-XYZ')
        c = Client()
        c.force_login(u)
        self.assertNotIn('SECRET-TITLE-XYZ', c.get('/care/dashboard/carer/').content.decode(),
                         'unverified carer sees patients\' open requests on the web dashboard')


# ====================================================================== SETTINGS / HEADERS (static security checks)
class HardeningTests(TestCase):
    def test_SEC22_settings_are_production_safe_by_default(self):
        from django.conf import settings
        import re
        src = open(settings.BASE_DIR / 'homecuras' / 'settings.py', encoding='utf8').read()
        self.assertNotIn("default=True, cast=bool)\nALLOWED", src)
        self.assertIsNone(re.search(r"DEBUG = config\('DEBUG', default=True", src), "DEBUG defaults to True")
        self.assertIsNone(re.search(r"SECRET_KEY = config\('SECRET_KEY', default='django-insecure", src), 'SECRET_KEY has an insecure built-in default')
        self.assertIsNone(re.search(r"ALLOWED_HOSTS = config\('ALLOWED_HOSTS', default='\*'", src), "ALLOWED_HOSTS defaults to '*'")
        self.assertIsNone(re.search(r"CORS_ALLOW_ALL', default=True", src), 'CORS allows every origin by default')

    def test_SEC23_security_headers_and_cookie_flags_configured(self):
        # Flags are "on unless DEBUG" so http://localhost dev works; assert the rule, not today's env.
        from django.conf import settings
        src = open(settings.BASE_DIR / 'homecuras' / 'settings.py', encoding='utf8').read()
        for needle in ("SESSION_COOKIE_SECURE = config('SESSION_COOKIE_SECURE', default=not DEBUG",
                       "CSRF_COOKIE_SECURE = config('CSRF_COOKIE_SECURE', default=not DEBUG",
                       'SECURE_CONTENT_TYPE_NOSNIFF = True', 'SECURE_HSTS_SECONDS'):
            self.assertIn(needle, src)
        self.assertTrue(settings.SECURE_CONTENT_TYPE_NOSNIFF)

    def test_SEC24_jwt_access_token_lifetime_is_short(self):
        from django.conf import settings
        self.assertLessEqual(settings.SIMPLE_JWT['ACCESS_TOKEN_LIFETIME'].total_seconds(), 3600,
                             'access tokens live 24h and cannot be revoked')

    def test_SEC25_private_documents_are_not_served_publicly(self):
        import os
        from django.conf import settings
        self.carer, _p = mk_carer('doc-owner@t.com')
        self.carer2, _p2 = mk_carer('doc-other@t.com')
        self.patient = mk_user('doc-pat@t.com')
        self.patient2 = mk_user('doc-pat2@t.com')
        self.admin = CustomUser.objects.create_superuser('doc-admin@t.com', PW, name='Admin')
        rel = 'documents/cnic/_e2e_probe.png'
        full = settings.MEDIA_ROOT / rel
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_bytes(b'\x89PNG\r\n\x1a\nprobe')
        try:
            prof = self.carer.carer_profile
            prof.cnic_front.name = rel
            prof.save()
            url = '/media/' + rel
            self.assertIn(Client().get(url).status_code, (302, 401, 403, 404), 'anonymous can read a CNIC')
            for who in (self.patient, self.carer2, self.patient2):
                c = Client(); c.force_login(who)
                self.assertEqual(c.get(url).status_code, 403, f'{who.email} can read another carer CNIC')
            for who in (self.carer, self.admin):
                c = Client(); c.force_login(who)
                resp = c.get(url)
                self.assertEqual(resp.status_code, 200)
                b''.join(resp.streaming_content)
                resp.close()
        finally:
            os.remove(full)

    def test_SEC26_sqlite_database_not_tracked_in_git(self):
        import subprocess
        from django.conf import settings
        out = subprocess.run(['git', 'ls-files', 'db.sqlite3'], cwd=settings.BASE_DIR, capture_output=True, text=True).stdout.strip()
        self.assertEqual(out, '', 'db.sqlite3 (users, password hashes) is committed to git')

    def test_SEC27_templates_escape_realtime_data(self):
        """The live-feed JavaScript builds HTML from WebSocket data: every interpolation of
        user-controlled fields must be escaped."""
        import re
        from django.conf import settings
        for rel, fields in (('care/carer_dashboard.html', ('d.title', 'd.location', 'd.description')),
                            ('care/request_detail.html', ('d.carer_name', 'd.category_display', 'd.profile_picture', 'd.profile_url'))):
            src = open(settings.BASE_DIR / 'templates' / rel, encoding='utf8').read()
            for f in fields:
                for m in re.finditer(r'\$\{\s*' + re.escape(f) + r'\s*\}', src):
                    self.fail(f'{rel}: ${{{f}}} is injected into innerHTML without escaping (stored XSS)')


# ====================================================================== WEBSOCKETS
class WebSocketTests(TransactionTestCase):
    def setUp(self):
        cache.clear()
        self.patient = mk_user('wp@t.com', 'receiver')
        self.patient2 = mk_user('wp2@t.com', 'receiver')
        self.cu, self.cp = mk_carer('wc@t.com')
        self.cu2, self.cp2 = mk_carer('wc2@t.com')
        self.doc_u, self.doc_p = mk_carer('wd@t.com', cat='doctor')
        self.unv_u, self.unv_p = mk_carer('wunv@t.com', verified=False)
        self.req = mk_request(self.patient)
        self.b = mk_booking(self.req, self.cp, '80', status='accepted')
        CareRequest.objects.filter(pk=self.req.pk).update(status='in_progress')

    def _tok(self, u):
        return str(AccessToken.for_user(u))

    async def _connect(self, path, user=None, token=None):
        from homecuras.asgi import application
        q = f'?token={token or self._tok(user)}' if (user or token) else ''
        comm = WebsocketCommunicator(application, path + q, headers=[(b'origin', b'http://testserver')])
        ok, code = await comm.connect()
        return comm, ok

    def run_async(self, coro):
        return async_to_sync(coro)()

    # -- auth -------------------------------------------------------
    def test_WS01_anonymous_and_bad_tokens_refused(self):
        async def go():
            for path in (f'/ws/tracking/{self.b.id}/', f'/ws/quote-feed/{self.req.id}/', '/ws/care-feed/nurse/', '/ws/chat/1/'):
                comm, ok = await self._connect(path)
                self.assertFalse(ok, f'anonymous connected to {path}')
                comm, ok = await self._connect(path, token='garbage')
                self.assertFalse(ok, f'garbage token connected to {path}')
        self.run_async(go)

    # -- tracking ---------------------------------------------------
    def test_WS02_tracking_refused_before_payment_allowed_after(self):
        async def go():
            comm, ok = await self._connect(f'/ws/tracking/{self.b.id}/', self.patient)
            self.assertFalse(ok, 'tracking opened before payment')
        self.run_async(go)
        pay_booking(self.b)

        async def go2():
            p, ok = await self._connect(f'/ws/tracking/{self.b.id}/', self.patient)
            self.assertTrue(ok)
            c, ok = await self._connect(f'/ws/tracking/{self.b.id}/', self.cu)
            self.assertTrue(ok)
            await c.send_json_to({'lat': 33.7, 'lng': 73.0})
            msg = await p.receive_json_from(timeout=3)
            self.assertEqual(msg['type'], 'location_update')
            self.assertEqual(msg['role'], 'carer')
            await p.disconnect()
            await c.disconnect()
        self.run_async(go2)

    def test_WS03_tracking_refused_for_outsiders(self):
        pay_booking(self.b)

        async def go():
            for u in (self.patient2, self.cu2):
                comm, ok = await self._connect(f'/ws/tracking/{self.b.id}/', u)
                self.assertFalse(ok, f'{u.email} joined someone else\'s live tracking')
        self.run_async(go)

    def test_WS04_tracking_validates_coordinates(self):
        pay_booking(self.b)

        async def go():
            p, ok = await self._connect(f'/ws/tracking/{self.b.id}/', self.patient)
            c, ok = await self._connect(f'/ws/tracking/{self.b.id}/', self.cu)
            for bad in ({'lat': 'nan', 'lng': 'nan'}, {'lat': 999, 'lng': 999}, {'lat': 'inf', 'lng': 0}, {'lat': 'x', 'lng': 1}, {'lat': 1}):
                await c.send_json_to(bad)
                self.assertTrue(await p.receive_nothing(timeout=0.5), f'bad coordinates {bad} were relayed to the other party')
            await c.send_json_to({'lat': 33.1, 'lng': 73.1})
            self.assertEqual((await p.receive_json_from(timeout=3))['lat'], 33.1)
            await p.disconnect()
            await c.disconnect()
        self.run_async(go)

    def test_WS05_tracking_refused_for_cancelled_booking(self):
        pay_booking(self.b)
        Booking.objects.filter(pk=self.b.pk).update(status='cancelled')

        async def go():
            comm, ok = await self._connect(f'/ws/tracking/{self.b.id}/', self.patient)
            self.assertFalse(ok)
        self.run_async(go)

    # -- quote feed ---------------------------------------------------
    def test_WS06_quote_feed_owner_only_and_live_updates(self):
        async def go():
            ok_comm, ok = await self._connect(f'/ws/quote-feed/{self.req.id}/', self.patient)
            self.assertTrue(ok)
            for u in (self.patient2, self.cu, self.cu2):
                comm, ok = await self._connect(f'/ws/quote-feed/{self.req.id}/', u)
                self.assertFalse(ok, f'{u.email} can watch another patient\'s quotes')
            await ok_comm.disconnect()
        self.run_async(go)

    def test_WS07_new_quote_is_pushed_live_to_patient(self):
        from asgiref.sync import sync_to_async

        async def go():
            comm, ok = await self._connect(f'/ws/quote-feed/{self.req.id}/', self.patient)
            self.assertTrue(ok)
            await sync_to_async(mk_booking)(self.req, self.cp2, '65')
            msg = await comm.receive_json_from(timeout=3)
            self.assertEqual(float(msg['bid_amount']), 65.0)
            self.assertTrue(msg['is_new'])
            await comm.disconnect()
        self.run_async(go)

    # -- care feed ----------------------------------------------------
    def test_WS08_care_feed_category_and_role_enforced(self):
        async def go():
            comm, ok = await self._connect('/ws/care-feed/nurse/', self.cu)
            self.assertTrue(ok)
            await comm.disconnect()
            comm, ok = await self._connect('/ws/care-feed/nurse/', self.doc_u)
            self.assertFalse(ok, 'doctor listening to the nurse feed')
            comm, ok = await self._connect('/ws/care-feed/nurse/', self.patient)
            self.assertFalse(ok, 'a patient listening to the carer feed')
        self.run_async(go)

    def test_WS09_unverified_carer_cannot_listen_to_feed(self):
        async def go():
            comm, ok = await self._connect('/ws/care-feed/nurse/', self.unv_u)
            self.assertFalse(ok, 'unverified carer receives live patient addresses/descriptions')
        self.run_async(go)

    def test_WS10_new_request_is_pushed_live_to_carers(self):
        from asgiref.sync import sync_to_async

        async def go():
            comm, ok = await self._connect('/ws/care-feed/nurse/', self.cu2)
            self.assertTrue(ok)
            await sync_to_async(mk_request)(self.patient2, 'Brand new request')
            msg = await comm.receive_json_from(timeout=3)
            self.assertEqual(msg['title'], 'Brand new request')
            self.assertIsNotNone(msg['distance_km'])
            await comm.disconnect()
        self.run_async(go)

    def test_WS11_busy_carer_gets_no_pushes(self):
        from asgiref.sync import sync_to_async

        async def go():
            comm, ok = await self._connect('/ws/care-feed/nurse/', self.cu)  # self.cp has an accepted booking
            self.assertTrue(ok)
            await sync_to_async(mk_request)(self.patient2, 'X')
            self.assertTrue(await comm.receive_nothing(timeout=0.7), 'busy carer still receives new requests')
            await comm.disconnect()
        self.run_async(go)

    # -- chat ---------------------------------------------------------
    def _room(self):
        from chat.views import get_or_create_room
        return get_or_create_room(self.b)

    def test_WS12_chat_participants_exchange_messages_outsiders_refused(self):
        room = self._room()

        async def go():
            a, ok = await self._connect(f'/ws/chat/{room.id}/', self.patient)
            self.assertTrue(ok)
            b, ok = await self._connect(f'/ws/chat/{room.id}/', self.cu)
            self.assertTrue(ok)
            await a.send_json_to({'message': 'hello <b>there</b>'})
            got = await b.receive_json_from(timeout=3)
            self.assertEqual(got['message'], 'hello <b>there</b>')
            self.assertEqual(got['sender_id'], self.patient.id)
            for u in (self.patient2, self.cu2):
                c, ok = await self._connect(f'/ws/chat/{room.id}/', u)
                self.assertFalse(ok, f'{u.email} joined a private chat')
            await a.disconnect()
            await b.disconnect()
        self.run_async(go)

    def test_WS13_chat_survives_malformed_input(self):
        room = self._room()

        async def go():
            a, ok = await self._connect(f'/ws/chat/{room.id}/', self.patient)
            await a.send_to(text_data='this is not json')
            await a.send_json_to({'message': ''})
            await a.send_json_to({'nope': 1})
            await a.send_json_to({'message': 'still alive'})
            try:
                got = await a.receive_json_from(timeout=3)
            except Exception as e:
                self.fail(f'chat socket died after malformed frame: {e!r}')
            self.assertEqual(got['message'], 'still alive')
            await a.disconnect()
        self.run_async(go)

    def test_WS14_chat_message_length_limited(self):
        room = self._room()

        async def go():
            a, ok = await self._connect(f'/ws/chat/{room.id}/', self.patient)
            await a.send_json_to({'message': 'A' * 100000})
            self.assertTrue(await a.receive_nothing(timeout=0.7), '100 KB websocket chat message was accepted and broadcast')
            await a.disconnect()
        self.run_async(go)

    def test_WS15_ws_messages_persist_and_show_in_rest(self):
        room = self._room()

        async def go():
            a, ok = await self._connect(f'/ws/chat/{room.id}/', self.patient)
            await a.send_json_to({'message': 'persist me'})
            await a.receive_json_from(timeout=3)
            await a.disconnect()
        self.run_async(go)
        self.assertTrue(Message.objects.filter(room=room, content='persist me').exists())
        self.assertEqual(client_for(self.cu).get(f'/api/chat/rooms/{room.id}/messages/').data['count'], 1)

    def test_WS16_rest_posted_chat_messages_reach_live_listeners(self):
        """FLOW GAP: a message sent through the REST endpoint is saved but never pushed to the
        other person's open chat socket or notifications."""
        room = self._room()
        n_before = Notification.objects.filter(recipient=self.patient).count()

        async def go():
            from asgiref.sync import sync_to_async
            a, ok = await self._connect(f'/ws/chat/{room.id}/', self.patient)
            await sync_to_async(lambda: client_for(self.cu).post(f'/api/chat/rooms/{room.id}/messages/', {'content': 'via rest'}, format='json'))()
            got = await a.receive_nothing(timeout=0.7)
            self.assertFalse(got, 'REST message was not delivered live to the recipient')
            await a.disconnect()
        self.run_async(go)
        self.assertGreater(Notification.objects.filter(recipient=self.patient).count(), n_before, 'REST chat message created no notification for the recipient')
