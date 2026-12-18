import os
import django
from datetime import datetime, date
import pytz

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'Faculty.settings')
django.setup()

from demo.models import StaffAttendanceRecord
from django.utils import timezone

riyadh_tz = pytz.timezone('Asia/Riyadh')
now = timezone.now().astimezone(riyadh_tz)
today = now.date()

records = StaffAttendanceRecord.objects.all().order_by('-timestamp')
print(f"Total staff attendance records: {records.count()}")

for r in records:
    local_time = r.timestamp.astimezone(riyadh_tz)
    print(f"ID: {r.id} | User: {r.user.username} | Status: {r.status} | Time (Riyadh): {local_time} | Date: {local_time.date()}")
