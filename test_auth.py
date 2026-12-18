import os
import sys
import django
from django.conf import settings

# Add the project root to the Python path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

# Setup Django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'Faculty.settings')
django.setup()

from django.contrib.auth import authenticate
from demo.models import User

# Test authentication
print("Testing authentication for freshman001...")
user = authenticate(username='freshman001', password='FS2026001123')
if user is not None:
    print(f"✅ Authentication successful!")
    print(f"User: {user.username}")
    print(f"Email: {user.email}")
    print(f"Active: {user.is_active}")
else:
    print("❌ Authentication failed!")
    print("Checking user details...")
    
    try:
        u = User.objects.get(username='freshman001')
        print(f"User exists in database: {u.username}")
        print(f"Password hash: {u.password}")
        print(f"Must change password: {u.must_change_password}")
        print(f"Is active: {u.is_active}")
    except Exception as e:
        print(f"Error: {e}")
