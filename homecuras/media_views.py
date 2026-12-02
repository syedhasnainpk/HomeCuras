"""Serve uploaded media with access control.

Profile pictures are shown publicly in listings. Everything under documents/
(CNIC, degree, PNC card, experience certificate) is identity data: only the
owning carer and staff may fetch it.
"""
import mimetypes
import posixpath

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponseForbidden

PUBLIC_PREFIXES = ('profile_pictures/',)


def protected_media(request, path):
    norm = posixpath.normpath(path).lstrip('/')
    if norm.startswith('..') or '\x00' in path:
        raise Http404
    full = (settings.MEDIA_ROOT / norm).resolve()
    if settings.MEDIA_ROOT.resolve() not in full.parents or not full.is_file():
        raise Http404

    if not norm.startswith(PUBLIC_PREFIXES):
        user = request.user
        if not user.is_authenticated:
            return HttpResponseForbidden('Login required.')
        if not (user.is_staff or _owns(user, norm)):
            return HttpResponseForbidden('Not allowed.')

    ctype = mimetypes.guess_type(str(full))[0] or 'application/octet-stream'
    resp = FileResponse(open(full, 'rb'), content_type=ctype)
    resp['X-Content-Type-Options'] = 'nosniff'
    resp['Content-Disposition'] = 'inline' if ctype.startswith('image/') or ctype == 'application/pdf' else 'attachment'
    if not norm.startswith(PUBLIC_PREFIXES):
        resp['Cache-Control'] = 'private, no-store'
    return resp


def _owns(user, norm):
    from care.models import CarerProfile
    profile = CarerProfile.objects.filter(user=user).first()
    if not profile:
        return False
    for field in ('cnic_front', 'cnic_back', 'degree', 'pnc_card', 'work_experience'):
        f = getattr(profile, field)
        if f and f.name == norm:
            return True
    return False
