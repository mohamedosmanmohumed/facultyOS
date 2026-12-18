from django.utils import timezone
from .models import SystemConfiguration, Semester, Notification

def system_config(request):
    config = SystemConfiguration.objects.first()
    current_semester = Semester.objects.filter(is_current=True).first()
    
    if not config:
        class DefaultConfig:
            faculty_name = 'Faculty'
            university_name = 'FacultyOS'
            academic_year = '2025-2026'
            academic_year_status = 'OPEN'
            is_holiday = False
        config = DefaultConfig()

    # Notification data for authenticated users
    notifications = []
    unread_count = 0
    profile_incomplete = False
    missing_fields = []

    if request.user.is_authenticated:
        user = request.user
        # Ensure profile completion notification exists if profile is incomplete
        if not user.is_profile_complete:
            profile_incomplete = True
            missing_fields = user.missing_profile_fields
            # Auto-create notification if none exists today
            from datetime import datetime as dt_mod, time as time_mod
            today = timezone.now().date()
            start_of_day = timezone.make_aware(dt_mod.combine(today, time_mod.min))
            end_of_day = timezone.make_aware(dt_mod.combine(today, time_mod.max))
            
            existing = Notification.objects.filter(
                user=user,
                notification_type='PROFILE',
                created_at__range=(start_of_day, end_of_day)
            ).exists()
            if not existing:
                Notification.objects.create(
                    user=user,
                    notification_type='PROFILE',
                    message=f"Your profile is incomplete. Please fill in: {', '.join(user.missing_profile_fields)}."
                )

        notifications = Notification.objects.filter(user=user).order_by('-created_at')[:15]
        unread_count = Notification.objects.filter(user=user, is_read=False).count()

    return {
        'sys_config': config,
        'current_semester': current_semester,
        'notifications': notifications,
        'unread_notifications_count': unread_count,
        'profile_incomplete': profile_incomplete,
        'missing_profile_fields': missing_fields,
    }
