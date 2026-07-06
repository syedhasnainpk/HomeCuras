"""
Minimal REST client for Safepay (https://getsafepay.com), reverse-engineered
from their official open-source Node.js SDK (github.com/getsafepay/node-core)
since no official Python SDK exists. Every endpoint/header/URL here is taken
directly from that SDK's source — not guessed — with one exception noted
below (the exact response envelope of a couple of calls should be confirmed
against a real sandbox response before going live, in case Safepay has since
changed field nesting).

Flow (Express Checkout — Safepay's own name for this pattern):
  1. create_session()      -> POST /order/payments/v3/           -> tracker token
  2. create_auth_token()   -> POST /client/passport/v1/token     -> short-lived tbt
  3. build_checkout_url()  -> assemble the hosted-checkout URL from (1) + (2)
  4. Patient pays on Safepay's hosted page, gets redirected back to redirect_url
     with ?tracker=<token> appended.
  5. fetch_tracker()       -> GET /reporter/api/v1/payments/{tracker} to confirm
     the state authoritatively (in addition to / instead of trusting the
     webhook, which can arrive slightly later).

Important: Safepay's Express Checkout ("mode": "payment") authorizes AND
captures the charge in one step — unlike Stripe, there is no merchant-
controlled "hold funds, capture later" here. Money lands in HomeCuras's own
merchant account immediately. The 85%/15% escrow logic in this project is
therefore enforced entirely at the *application* level (see payments/services.py):
we don't write the payout ledger entry, and don't disburse to the carer's
IBAN, until the booking is marked complete — Safepay itself has already been
paid in full by then.
"""
import hashlib
import hmac
import logging

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

_HOSTS = {
    'sandbox': 'https://sandbox.api.getsafepay.com',
    'production': 'https://api.getsafepay.com',
}
_CHECKOUT_HOSTS = {
    'sandbox': 'https://sandbox.api.getsafepay.com/embedded/',
    'production': 'https://getsafepay.com/embedded/',
}


class SafepayError(Exception):
    pass


def _base_url():
    return _HOSTS.get(settings.SAFEPAY_ENVIRONMENT, _HOSTS['sandbox'])


def _headers():
    return {
        'x-sfpy-merchant-secret': settings.SAFEPAY_SECRET_KEY,
        'Content-Type': 'application/json',
        'Accept': 'application/json',
    }


def _request(method, path, **kwargs):
    url = f'{_base_url()}{path}'
    try:
        resp = requests.request(method, url, headers=_headers(), timeout=15, **kwargs)
    except requests.RequestException as exc:
        raise SafepayError(f'Network error calling Safepay: {exc}') from exc

    if resp.status_code >= 400:
        raise SafepayError(f'Safepay {method} {path} -> {resp.status_code}: {resp.text[:300]}')
    try:
        return resp.json()
    except ValueError:
        raise SafepayError(f'Safepay {method} {path} returned non-JSON: {resp.text[:300]}')


def create_session(amount_minor, currency, order_id, metadata=None):
    """Create a payment session ("tracker"). amount_minor is in the smallest
    currency unit (e.g. paisas for PKR — PKR 450.00 = 45000), matching how
    Safepay's own examples express amounts."""
    body = {
        'merchant_api_key': settings.SAFEPAY_API_KEY,
        'intent': 'CYBERSOURCE',
        'mode': 'payment',
        'entry_mode': 'raw',
        'currency': currency,
        'amount': int(amount_minor),
        'metadata': {'order_id': str(order_id), **(metadata or {})},
        'include_fees': False,
    }
    data = _request('POST', '/order/payments/v3/', json=body)
    tracker = data.get('data', {}).get('tracker', {})
    token = tracker.get('token')
    if not token:
        raise SafepayError(f'Safepay session response missing tracker token: {data}')
    return token


def create_auth_token():
    """Short-lived (~1hr) token bound to the hosted checkout page."""
    data = _request('POST', '/client/passport/v1/token', json={})
    token = data.get('data')
    if not token:
        raise SafepayError(f'Safepay passport response missing token: {data}')
    return token


def build_checkout_url(tracker, tbt, redirect_url, cancel_url, source='hosted', user_id=None):
    env = settings.SAFEPAY_ENVIRONMENT
    base = _CHECKOUT_HOSTS.get(env, _CHECKOUT_HOSTS['sandbox'])
    params = {
        'environment': env,
        'tracker': tracker,
        'tbt': tbt,
        'source': source,
        'redirect_url': redirect_url,
        'cancel_url': cancel_url,
    }
    if user_id:
        params['user_id'] = user_id
    query = '&'.join(f'{k}={requests.utils.quote(str(v), safe="")}' for k, v in params.items() if v is not None)
    return f'{base}?{query}'


def fetch_tracker(tracker):
    """GET the authoritative status of a tracker — use this on the return-URL
    landing page in addition to (or instead of) waiting for the webhook."""
    return _request('GET', f'/reporter/api/v1/payments/{tracker}')


def refund_tracker(tracker, amount_minor=None):
    body = {'amount': int(amount_minor)} if amount_minor is not None else {}
    return _request('POST', f'/order/payments/v3/{tracker}/refund', json=body)


def void_tracker(tracker):
    return _request('POST', f'/order/payments/v3/{tracker}/void', json={})


def verify_webhook_signature(raw_body: bytes, signature_header: str, secret: str) -> bool:
    """HMAC-SHA512 over the raw request body, per Safepay's docs."""
    if not signature_header or not secret:
        return False
    computed = hmac.new(secret.encode('utf-8'), raw_body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(computed, signature_header)
