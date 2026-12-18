import os

filepath = r'c:\Users\Mubar\Desktop\FacultyOs\demo\views_profile.py'
new_views = """

from django.views.decorators.http import require_POST
from .models import Notification

@login_required
@require_POST
def mark_notifications_read(request):
    from django.http import JsonResponse
    Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
    return JsonResponse({'status': 'ok'})
"""

with open(filepath, 'a', encoding='utf-8') as f:
    f.write(new_views)
print("Done")
