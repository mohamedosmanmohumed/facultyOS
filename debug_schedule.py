#!/usr/bin/env python
import os
import django
import sys

# Setup Django
sys.path.append(r'c:\Users\Mubar\Desktop\facultyos')
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'demo.settings')
django.setup()

from demo.models import DailySession, SystemConfiguration, Classroom
from datetime import datetime, timedelta

def debug_schedule_times():
    print("=== SCHEDULE TIME DEBUG ===\n")
    
    # Get system configuration
    config = SystemConfiguration.objects.first()
    if not config:
        print("❌ No system configuration found!")
        return
    
    print("📋 System Configuration:")
    print(f"   Morning start: {config.morning_session_start_time}")
    print(f"   Morning slots: {config.morning_session_slots}")
    print(f"   Morning durations: {config.morning_session_durations}")
    print(f"   Morning break after: {config.morning_break_after_slot}")
    print(f"   Morning break duration: {config.morning_break_duration}")
    print(f"   Afternoon start: {config.afternoon_session_start_time}")
    print(f"   Afternoon slots: {config.afternoon_session_slots}")
    print(f"   Afternoon durations: {config.afternoon_session_durations}")
    print(f"   Afternoon break after: {config.afternoon_break_after_slot}")
    print(f"   Afternoon break duration: {config.afternoon_break_duration}")
    print()
    
    # Get some sample sessions
    sessions = DailySession.objects.all()[:10]
    if not sessions:
        print("❌ No DailySession records found!")
        return
    
    print("📅 Sample DailySession records:")
    for session in sessions:
        print(f"   {session.get_day_of_week_display()} Session {session.session_number}:")
        print(f"     Course: {session.course.name}")
        print(f"     Classroom: {session.classroom.name} ({session.classroom.get_shift_display()})")
        print(f"     Stored time: {session.start_time} - {session.end_time}")
        print(f"     Teacher: {session.teacher.get_full_name() or session.teacher.username}")
        
        # Calculate expected time based on configuration
        classroom = session.classroom
        if classroom.shift == 'AFTERNOON':
            shift_start_time = config.afternoon_session_start_time
            break_after = config.afternoon_break_after_slot
            break_dur = config.afternoon_break_duration
            durations_raw = config.afternoon_session_durations.split(',')
        elif classroom.shift == 'FRESH':
            shift_start_time = config.fresh_session_start_time
            break_after = config.fresh_break_after_slot
            break_dur = config.fresh_break_duration
            durations_raw = config.fresh_session_durations.split(',')
        else:
            shift_start_time = config.morning_session_start_time
            break_after = config.morning_break_after_slot
            break_dur = config.morning_break_duration
            durations_raw = config.morning_session_durations.split(',')
        
        durations = [int(d) for d in durations_raw]
        session_number = session.session_number
        
        # Calculate expected time
        dummy_date = datetime.today()
        start_datetime = datetime.combine(dummy_date, shift_start_time)
        
        offset_minutes = sum(durations[:session_number-1])
        if session_number > break_after:
            offset_minutes += break_dur
            
        expected_start = start_datetime + timedelta(minutes=offset_minutes)
        this_duration = durations[session_number-1] if len(durations) >= session_number else 60
        expected_end = expected_start + timedelta(minutes=this_duration)
        
        print(f"     Expected time: {expected_start.time()} - {expected_end.time()}")
        
        # Check if they match
        if session.start_time == expected_start.time() and session.end_time == expected_end.time():
            print(f"     ✅ Times match!")
        else:
            print(f"     ❌ Times MISMATCH!")
            print(f"        Start diff: {expected_start.time()} vs {session.start_time}")
            print(f"        End diff: {expected_end.time()} vs {session.end_time}")
        
        print()

if __name__ == "__main__":
    debug_schedule_times()
