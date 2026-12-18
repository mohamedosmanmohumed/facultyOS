from django.contrib.auth import authenticate
from demo.models import User

def check():
    u = User.objects.filter(username='dean').first()
    if not u:
        print("User 'dean' not found.")
        return
    
    # Try manual check
    correct = u.check_password('dean123')
    print(f"Password 'dean123' correct (manual): {correct}")
    
    # Try authenticate
    user = authenticate(username='dean', password='dean123')
    print(f"Authenticate success: {user is not None}")

if __name__ == "__main__":
    import os
    import django
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'Faculty.settings')
    django.setup()
    check()
