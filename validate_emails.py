import os
import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "Faculty.settings")
django.setup()

from demo.models import User, Notification
from django.core.validators import validate_email
from django.core.exceptions import ValidationError

def run():
    invalid_email_users = []
    
    # Exclude superusers/admins just to be safe, or check everyone who has logged in or is active
    users = User.objects.all()
    for user in users:
        # If no email or invalid email
        if not user.email:
            invalid_email_users.append(user)
            continue
            
        try:
            validate_email(user.email)
        except ValidationError:
            invalid_email_users.append(user)
            
    # Send notification to those users
    notifications_to_create = []
    for user in invalid_email_users:
        # Check if they already have an unread notification about this to avoid spamming
        already_notified = Notification.objects.filter(
            user=user, 
            title="Action Required: Update Your Email",
            is_read=False
        ).exists()
        
        if not already_notified:
            notifications_to_create.append(
                Notification(
                    user=user,
                    title="Action Required: Update Your Email",
                    purpose="Profile Update",
                    message="We noticed that your current email address format is invalid. Please update it in your profile to continue receiving important updates.",
                    notification_type="PROFILE"
                )
            )
            
    if notifications_to_create:
        Notification.objects.bulk_create(notifications_to_create)
        print(f"Sent email update notifications to {len(notifications_to_create)} users.")
    else:
        print("No new notifications needed.")

if __name__ == '__main__':
    run()
