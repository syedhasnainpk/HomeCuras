from django import template
from care.models import haversine_km

register = template.Library()


@register.filter
def distance_to(a, b):
    """{{ carer|distance_to:care_request }} -> "4.2" (km) or None if either
    side hasn't got coordinates yet."""
    lat_a, lng_a = getattr(a, 'latitude', None), getattr(a, 'longitude', None)
    lat_b, lng_b = getattr(b, 'latitude', None), getattr(b, 'longitude', None)
    if None in (lat_a, lng_a, lat_b, lng_b):
        return None
    return round(haversine_km(lat_a, lng_a, lat_b, lng_b), 1)
