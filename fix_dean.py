import os
import django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'Faculty.settings')
django.setup()

from demo.models import User
from django.contrib.auth import authenticate

u, created = User.objects.get_or_create(username='dean', defaults={'role': 'DEAN'})
u.set_password('dean123')
u.must_change_password = True
u.save()

print(f"User 'dean' ready. Password: 'dean123'")
print(f"Auth verification: {authenticate(username='dean', password='dean123') is not None}")
