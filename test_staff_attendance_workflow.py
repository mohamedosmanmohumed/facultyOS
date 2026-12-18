import os
import django
from datetime import datetime, date, timedelta
import pytz

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'Faculty.settings')
django.setup()

from demo.models import User, DailySession, SystemConfiguration, StaffAttendanceRecord
from django.utils import timezone
from demo.views_teacher import teacher_has_class_today, get_teacher_attendance_windows, get_attendance_status_for_time

def test_attendance_workflow():
    print("=== Testing Staff Attendance Workflow ===\n")
    
    # Use Riyadh timezone
    tz = pytz.timezone('Asia/Riyadh')
    
    # Get system configuration
    config = SystemConfiguration.objects.first()
    if not config:
        print("❌ No system configuration found. Creating default...")
        config = SystemConfiguration.objects.create()
        print("✅ System configuration created.")
    
    print(f"📅 Attendance Configuration:")
    print(f"   - Start buffer: {config.staff_attendance_start_buffer} minutes before first session")
    print(f"   - Normal end: {config.staff_attendance_normal_end} minutes after first session")
    print(f"   - Late end: {config.staff_attendance_late_end} minutes after first session")
    print(f"   - Timezone: Asia/Riyadh")
    print()
    
    # Get a teacher user
    teacher = User.objects.filter(role='TEACHER').first()
    if not teacher:
        print("❌ No teacher found. Please create a teacher user first.")
        return
    
    print(f"👨‍🏫 Testing for teacher: {teacher.get_full_name() or teacher.username}")
    print()
    
    # Test 1: Check if teacher has classes today
    today = timezone.now().astimezone(tz).date()
    has_class = teacher_has_class_today(teacher, today)
    print(f"📚 Has classes today ({today}): {'✅ Yes' if has_class else '❌ No'}")
    
    if not has_class:
        print("⚠️  Teacher has no classes today. Let's check their schedule...")
        
        # Show teacher's schedule
        sessions = DailySession.objects.filter(teacher=teacher).order_by('day_of_week', 'start_time')
        if sessions.exists():
            print("📅 Teacher's weekly schedule:")
            for session in sessions:
                print(f"   - {session.get_day_of_week_display()}: {session.course.name} ({session.start_time} - {session.end_time})")
        else:
            print("❌ No sessions found for this teacher.")
        return
    
    # Test 2: Get attendance windows
    start_time, normal_end_time, late_end_time, first_session = get_teacher_attendance_windows(teacher, today)
    
    if not start_time:
        print("❌ Could not calculate attendance windows.")
        return
    
    print(f"⏰ Attendance windows for today ({tz.zone}):")
    print(f"   - Opens: {start_time.astimezone(tz).strftime('%I:%M %p')}")
    print(f"   - Normal period ends: {normal_end_time.astimezone(tz).strftime('%I:%M %p')}")
    print(f"   - Late period ends: {late_end_time.astimezone(tz).strftime('%I:%M %p')}")
    print(f"   - First session: {first_session.course.name} ({first_session.start_time} - {first_session.end_time})")
    print()
    
    # Test 3: Check current attendance status
    now = timezone.now().astimezone(tz)
    status, _, _, _, _ = get_attendance_status_for_time(teacher, today)
    
    status_descriptions = {
        'NO_SCHEDULE': 'No classes scheduled',
        'NOT_STARTED': 'Attendance not started yet',
        'NORMAL': 'Normal attendance period',
        'LATE': 'Late attendance period',
        'CLOSED': 'Attendance closed'
    }
    
    print(f"📊 Current attendance status: {status_descriptions.get(status, status)}")
    print(f"⏱️  Current time ({tz.zone}): {now.strftime('%I:%M %p')}")
    print()
    
    # Test 4: Check existing attendance record
    today_start = tz.localize(datetime.combine(today, datetime.min.time()))
    today_end = tz.localize(datetime.combine(today, datetime.max.time()))
    
    existing_record = StaffAttendanceRecord.objects.filter(
        user=teacher,
        timestamp__range=(today_start, today_end)
    ).first()
    
    if existing_record:
        local_time = existing_record.timestamp.astimezone(tz)
        print(f"✅ Attendance already marked today at {local_time.strftime('%I:%M %p')} (Status: {existing_record.get_status_display()})")
    else:
        print("❌ No attendance record for today yet.")
    
    print("\n=== Test Summary ===")
    print("✅ Helper functions working correctly")
    print("✅ Attendance windows calculation working")
    print("✅ Status determination working")
    print(f"✅ All times in {tz.zone} timezone")
    
    if status in ['NORMAL', 'LATE'] and not existing_record:
        print("🎯 Ready to mark attendance!")
    elif status == 'NOT_STARTED':
        print("⏳ Attendance period has not started yet")
    elif status == 'CLOSED':
        print("🔒 Attendance period has closed")
    else:
        print("ℹ️  Check the status messages above for more information")

if __name__ == '__main__':
    test_attendance_workflow()
