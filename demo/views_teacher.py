from django.shortcuts import render, redirect, get_object_or_404, reverse
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from django.http import JsonResponse
from django.db import models
from .models import User, DailySession, Course, SystemConfiguration, StudentProfile, Classroom, AttendanceSession, AttendanceRecord, AttendanceUnlockRequest, AssessmentSegment, AssessmentSubmission, Grade, Notification, CourseOutline, CourseDocument, StaffAttendanceRecord, GlobalAttendanceSuspension
from datetime import datetime, timedelta, date
import json
import pytz
import math

def calculate_distance(lat1, lon1, lat2, lon2):
    """
    Calculate the great circle distance between two points 
    on the earth (specified in decimal degrees)
    """
    # Convert decimal degrees to radians 
    lat1, lon1, lat2, lon2 = map(math.radians, [float(lat1), float(lon1), float(lat2), float(lon2)])

    # Haversine formula 
    dlon = lon2 - lon1 
    dlat = lat2 - lat1 
    a = math.sin(dlat/2)**2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon/2)**2
    c = 2 * math.asin(math.sqrt(a)) 
    r = 6371 # Radius of earth in kilometers. Use 3956 for miles
    return c * r * 1000 # Convert to meters

def is_within_square_geofence(lat, lon, center_lat, center_lon, half_side_m=1000):
    """
    Check if a point is inside a square geofence centered at campus.
    Default half side is 1000m => square size is 2000m x 2000m.
    """
    lat_m_per_deg = 111320.0
    center_lat_f = float(center_lat)
    lon_m_per_deg = lat_m_per_deg * math.cos(math.radians(center_lat_f))
    if lon_m_per_deg <= 0:
        lon_m_per_deg = 1.0

    lat_diff_m = abs(float(lat) - center_lat_f) * lat_m_per_deg
    lon_diff_m = abs(float(lon) - float(center_lon)) * lon_m_per_deg
    return lat_diff_m <= half_side_m and lon_diff_m <= half_side_m

def get_day_code_from_date(d):
    """Convert a date to the day code used in DailySession (SAT, SUN, etc.)."""
    day_map = {5: 'SAT', 6: 'SUN', 0: 'MON', 1: 'TUE', 2: 'WED', 3: 'THU', 4: 'FRI'}
    return day_map.get(d.weekday(), '')

def teacher_has_class_today(teacher, target_date=None):
    """Check if teacher has any classes scheduled for the given date."""
    tz = pytz.timezone('Asia/Riyadh')
    if target_date is None:
        target_date = timezone.now().astimezone(tz).date()
    
    day_code = get_day_code_from_date(target_date)
    if not day_code:
        return False
    
    return DailySession.objects.filter(
        teacher=teacher,
        day_of_week=day_code
    ).exists()

def get_teacher_attendance_windows(teacher, target_date=None):
    """Calculate attendance windows based on first session per shift."""
    tz = pytz.timezone('Asia/Riyadh')
    config = SystemConfiguration.objects.first()
    if not config:
        return None, None, None, None
    
    if target_date is None:
        target_date = timezone.now().astimezone(tz).date()
    
    day_code = get_day_code_from_date(target_date)
    if not day_code:
        return None, None, None, None
    
    # Get teacher's sessions for this day, ordered by start time
    sessions = DailySession.objects.filter(
        teacher=teacher,
        day_of_week=day_code
    ).select_related('classroom').order_by('start_time')
    
    if not sessions.exists():
        return None, None, None, None
    
    # Build windows using the first session of each shift.
    shift_first_sessions = {}
    for session in sessions:
        shift = session.classroom.shift
        if shift not in shift_first_sessions:
            shift_first_sessions[shift] = session

    windows = []
    for first_session in shift_first_sessions.values():
        session_start_dt = tz.localize(datetime.combine(target_date, first_session.start_time))
        windows.append({
            'first_session': first_session,
            'start_time': session_start_dt - timedelta(minutes=config.staff_attendance_start_buffer),
            'normal_end_time': session_start_dt + timedelta(minutes=config.staff_attendance_normal_end),
            'late_end_time': session_start_dt + timedelta(minutes=config.staff_attendance_late_end),
        })

    windows.sort(key=lambda w: w['start_time'])
    now = timezone.now().astimezone(tz)

    # Active shift window
    for window in windows:
        if window['start_time'] <= now <= window['late_end_time']:
            return window['start_time'], window['normal_end_time'], window['late_end_time'], window['first_session']

    # Upcoming shift window
    for window in windows:
        if now < window['start_time']:
            return window['start_time'], window['normal_end_time'], window['late_end_time'], window['first_session']

    # All windows closed; return last one for context.
    last_window = windows[-1]
    return last_window['start_time'], last_window['normal_end_time'], last_window['late_end_time'], last_window['first_session']

def get_attendance_status_for_time(teacher, target_date=None):
    """Determine the current attendance status for a teacher."""
    tz = pytz.timezone('Asia/Riyadh')
    now = timezone.now().astimezone(tz)
    start_time, normal_end_time, late_end_time, first_session = get_teacher_attendance_windows(teacher, target_date)
    
    if not start_time:
        return 'NO_SCHEDULE', None, None, None, None
    
    if now < start_time:
        return 'NOT_STARTED', start_time, normal_end_time, late_end_time, first_session
    elif start_time <= now <= normal_end_time:
        return 'NORMAL', start_time, normal_end_time, late_end_time, first_session
    elif normal_end_time < now <= late_end_time:
        return 'LATE', start_time, normal_end_time, late_end_time, first_session
    else:
        return 'CLOSED', start_time, normal_end_time, late_end_time, first_session

def teacher_required(view_func):
    def wrapper(request, *args, **kwargs):
        if request.user.is_authenticated and (request.user.role == 'TEACHER' or request.user.role == 'DEVELOPER'):
            return view_func(request, *args, **kwargs)
        messages.error(request, "Access denied. Teacher privileges required.")
        return redirect('dashboard')
    return wrapper

def get_week_dates(week_offset=0):
    """Get the start (Saturday) and end (Friday) dates for a given week offset."""
    today = timezone.localdate()
    # Find the most recent Saturday (week starts on Saturday)
    days_since_saturday = (today.weekday() + 2) % 7  # Saturday = 0 offset
    week_start = today - timedelta(days=days_since_saturday) + timedelta(weeks=week_offset)
    week_end = week_start + timedelta(days=6)
    return week_start, week_end

def get_session_time_window(session, target_date, config):
    """Calculate the actual datetime window for a session on a given date.
    Returns (unlock_time, lock_time) as timezone-aware datetimes.
    Unlock = 5 min before start, Lock = 10 min after end."""
    import pytz
    tz = pytz.timezone('Asia/Riyadh')
    
    start_dt = tz.localize(datetime.combine(target_date, session.start_time))
    end_dt = tz.localize(datetime.combine(target_date, session.end_time))
    
    unlock_time = start_dt - timedelta(minutes=5)
    lock_time = end_dt + timedelta(minutes=10)
    
    return unlock_time, lock_time

@login_required
@teacher_required
def teacher_dashboard(request):
    my_sessions = DailySession.objects.filter(teacher=request.user)
    my_courses_count = my_sessions.values('course').distinct().count()
    my_classes_count = my_sessions.values('classroom').distinct().count()
    
    stats = {
        'my_courses_count': my_courses_count,
        'my_classes_count': my_classes_count,
        'upcoming_exams': 0,
    }
    
    # Calculate missed sessions for the last 7 days
    now = timezone.now()
    today = now.date()
    
    missed_sessions = []
    global_suspensions = list(GlobalAttendanceSuspension.objects.filter(
        models.Q(end_date__isnull=True) | models.Q(end_date__gte=today - timedelta(days=6)),
        start_date__lte=today
    ))
    # Loop back 7 days
    for i in range(7):
        target_date = today - timedelta(days=i)
        is_globally_suspended = any(
            s.start_date <= target_date and (s.end_date is None or s.end_date >= target_date)
            for s in global_suspensions
        )
        if is_globally_suspended:
            continue

        day_code = get_day_code_from_date(target_date)
        
        if not day_code:
            continue

        # Sessions for this teacher on this day_code
        teachers_sessions_on_date = DailySession.objects.filter(
            teacher=request.user,
            day_of_week=day_code
        ).order_by('start_time')
        
        # Attendance sessions already submitted for this date
        submitted_sessions = AttendanceSession.objects.filter(
            daily_session__teacher=request.user,
            date=target_date,
            is_submitted=True
        ).values_list('daily_session_id', flat=True)
        
        for s in teachers_sessions_on_date:
            if s.id not in submitted_sessions:
                # Check if session completion time passed on that date
                session_dt_end = timezone.make_aware(datetime.combine(target_date, s.end_time))
                if now > session_dt_end:
                    # Check for existing request
                    existing_request = AttendanceUnlockRequest.objects.filter(
                        daily_session=s,
                        date=target_date
                    ).first()
                    
                    missed_sessions.append({
                        'session': s,
                        'is_pending': existing_request and existing_request.status == 'PENDING',
                        'is_approved': existing_request and existing_request.status == 'APPROVED',
                        'date_str': target_date.strftime('%Y-%m-%d'),
                        'date': target_date
                    })
    
    # Sort missed sessions by date descending
    missed_sessions.sort(key=lambda x: x['date'], reverse=True)

    # Get distinct course/classroom combinations for the dashboard (MySQL compatible)
    from .models import Semester, Course
    current_sem = Semester.objects.filter(is_current=True).first()
    raw_sessions = DailySession.objects.filter(
        teacher=request.user, 
        course__semester=current_sem
    ).select_related('course', 'classroom__level')
    
    my_course_sessions = []
    seen = set()
    for s in raw_sessions:
        key = (s.course_id, s.classroom_id)
        if key not in seen:
            my_course_sessions.append(s)
            seen.add(key)

    # Get staff attendance information (teacher-only)
    from demo.views_teacher import teacher_has_class_today, get_attendance_status_for_time
    is_teacher = request.user.role == 'TEACHER'
    has_class_today = is_teacher and teacher_has_class_today(request.user)
    attendance_status, start_time, normal_end_time, late_end_time, first_session = get_attendance_status_for_time(request.user)
    if not is_teacher:
        attendance_status, start_time, normal_end_time, late_end_time, first_session = ('NO_SCHEDULE', None, None, None, None)
    
    # Calculate countdown if attendance hasn't started
    countdown_data = None
    if has_class_today and attendance_status == 'NOT_STARTED' and start_time:
        import pytz
        tz = pytz.timezone('Asia/Riyadh')
        now = timezone.now().astimezone(tz)
        time_diff = start_time - now
        if time_diff.total_seconds() > 0:
            countdown_data = {
                'total_seconds': int(time_diff.total_seconds()),
                'hours': time_diff.seconds // 3600,
                'minutes': (time_diff.seconds % 3600) // 60,
                'seconds': time_diff.seconds % 60,
                'start_time': start_time.strftime('%I:%M %p')
            }

    return render(request, 'demo/teacher_dashboard.html', {
        'stats': stats,
        'missed_sessions': missed_sessions,
        'my_course_sessions': my_course_sessions,
        'attendance': {
            'has_class_today': has_class_today,
            'status': attendance_status,
            'start_time': start_time,
            'normal_end_time': normal_end_time,
            'late_end_time': late_end_time,
            'first_session': first_session,
            'countdown': countdown_data
        }
    })

@login_required
@teacher_required
def teacher_request_unlock(request, session_id, date_str):
    session = get_object_or_404(DailySession, id=session_id, teacher=request.user)
    try:
        target_date = datetime.strptime(date_str, '%Y-%m-%d').date()
    except ValueError:
        messages.error(request, "Invalid date format.")
        return redirect('teacher_dashboard')
        
    # Check if request already exists
    req, created = AttendanceUnlockRequest.objects.get_or_create(
        daily_session=session,
        date=target_date,
        teacher=request.user,
        defaults={'status': 'PENDING'}
    )
    
    if not created and req.status != 'PENDING':
        req.status = 'PENDING'
        req.save()
        
    messages.success(request, f"Unlock request sent to the Dean for {session.course.name}.")
    return redirect('teacher_dashboard')

@login_required
@teacher_required
def teacher_schedule(request):
    config = SystemConfiguration.objects.first()
    if not config:
        config = SystemConfiguration.objects.create()
    
    # Week navigation
    week_offset = int(request.GET.get('week', 0))
    week_start, week_end = get_week_dates(week_offset)
    
    # Get all sessions for this teacher
    all_sessions = DailySession.objects.filter(
        teacher=request.user
    ).select_related('course', 'classroom', 'classroom__level')
    
    # Determine shifts this teacher teaches in (filter out blank/null shift values)
    teacher_shifts = list(
        all_sessions.values_list('classroom__shift', flat=True)
        .exclude(classroom__shift='').exclude(classroom__shift__isnull=True)
        .distinct()
    )
    show_shift_tabs = len(teacher_shifts) > 1
    
    # Selected shift
    selected_shift = request.GET.get('shift', '')
    if not selected_shift and teacher_shifts:
        selected_shift = teacher_shifts[0]
    
    # Filter sessions by shift if applicable
    if selected_shift:
        sessions = all_sessions.filter(classroom__shift=selected_shift)
    else:
        sessions = all_sessions
    
    # Determine slots & config based on selected shift
    if selected_shift == 'AFTERNOON':
        active_slots = config.afternoon_session_slots
        break_after = config.afternoon_break_after_slot
        break_dur = config.afternoon_break_duration
        shift_start = config.afternoon_session_start_time
        durations = [int(d) for d in config.afternoon_session_durations.split(',') if d] if config.afternoon_session_durations else [60] * active_slots
    elif selected_shift == 'FRESH':
        active_slots = config.fresh_session_slots
        break_after = config.fresh_break_after_slot
        break_dur = config.fresh_break_duration
        shift_start = config.fresh_session_start_time
        durations = [int(d) for d in config.fresh_session_durations.split(',') if d] if config.fresh_session_durations else [60] * active_slots
    else:
        active_slots = config.morning_session_slots
        break_after = config.morning_break_after_slot
        break_dur = config.morning_break_duration
        shift_start = config.morning_session_start_time
        durations = [int(d) for d in config.morning_session_durations.split(',') if d] if config.morning_session_durations else [60] * active_slots

    # Build header_slots (sessions + break columns)
    from datetime import timedelta, datetime as dt
    dummy_date = dt.today()
    base_dt = dt.combine(dummy_date, shift_start)
    header_slots = []
    current_offset = 0
    for slot in range(1, active_slots + 1):
        interval = durations[slot - 1] if len(durations) >= slot else 60
        s_start = base_dt + timedelta(minutes=current_offset)
        s_end = s_start + timedelta(minutes=interval)
        header_slots.append({
            'type': 'session',
            'number': slot,
            'start_time': s_start.time(),
            'end_time': s_end.time(),
        })
        current_offset += interval
        if slot == break_after and break_dur > 0:
            b_start = base_dt + timedelta(minutes=current_offset)
            b_end = b_start + timedelta(minutes=break_dur)
            header_slots.append({
                'type': 'break',
                'start_time': b_start.time(),
                'end_time': b_end.time(),
                'duration': break_dur,
            })
            current_offset += break_dur

    # Build sessions lookup dict { (day_code, slot_num): session }
    sessions_dict = {}
    for session in sessions:
        sessions_dict[(session.day_of_week, session.session_number)] = session

    work_days_list = config.get_work_days_list()

    # Build grid rows with date + attendance status
    schedule_rows = []
    for i in range(7):
        day_date = week_start + timedelta(days=i)
        day_code = get_day_code_from_date(day_date)
        if day_code not in work_days_list:
            continue
        day_name = dict(DailySession.DAY_CHOICES).get(day_code, day_code)
        
        row_cells = []
        for slot_info in header_slots:
            if slot_info['type'] == 'session':
                session = sessions_dict.get((day_code, slot_info['number']))
                att_status = None
                if session:
                    att_session_obj = AttendanceSession.objects.filter(
                        daily_session=session, date=day_date
                    ).first()
                    if att_session_obj and att_session_obj.is_submitted:
                        att_status = 'submitted'
                    elif att_session_obj:
                        att_status = 'in_progress'
                row_cells.append({
                    'type': 'session',
                    'session': session,
                    'date': day_date,
                    'date_str': day_date.strftime('%Y-%m-%d'),
                    'att_status': att_status,
                    'slot_info': slot_info,
                })
            else:
                row_cells.append({'type': 'break'})

        schedule_rows.append({
            'day_name': day_name,
            'day_code': day_code,
            'day_date': day_date,
            'is_today': day_date == timezone.localdate(),
            'cells': row_cells,
        })

    shift_display = dict(Classroom.SHIFT_CHOICES)

    return render(request, 'demo/teacher_schedule.html', {
        'schedule_rows': schedule_rows,
        'header_slots': header_slots,
        'config': config,
        'week_offset': week_offset,
        'week_start': week_start,
        'week_end': week_end,
        'show_shift_tabs': show_shift_tabs,
        'teacher_shifts': [(s, shift_display.get(s, s)) for s in teacher_shifts],
        'selected_shift': selected_shift,
    })

@login_required
@teacher_required
def teacher_courses(request):
    sessions = DailySession.objects.filter(
        teacher=request.user
    ).select_related('course', 'classroom', 'classroom__level').order_by('course__name')
    
    courses_dict = {}
    for sess in sessions:
        if sess.course.id not in courses_dict:
            courses_dict[sess.course.id] = {
                'course': sess.course,
                'classrooms': set()
            }
        courses_dict[sess.course.id]['classrooms'].add(sess.classroom)
    
    assigned_courses = courses_dict.values()
    
    return render(request, 'demo/teacher_courses.html', {
        'assigned_courses': assigned_courses,
    })

@login_required
@teacher_required
def take_attendance(request, session_id, date_str):
    config = SystemConfiguration.objects.first()
    if not config:
        config = SystemConfiguration.objects.create()
    
    session = get_object_or_404(DailySession, id=session_id, teacher=request.user)
    target_date = datetime.strptime(date_str, '%Y-%m-%d').date()
    
    # Check day matches
    expected_day_code = get_day_code_from_date(target_date)
    if session.day_of_week != expected_day_code:
        messages.error(request, "This session is not scheduled for this date.")
        return redirect('teacher_schedule')
    
    # Get or create attendance session
    att_session, created = AttendanceSession.objects.get_or_create(
        daily_session=session,
        date=target_date,
        defaults={'teacher': request.user}
    )
    
    # Time-lock check
    now = timezone.now()
    unlock_time, lock_time = get_session_time_window(session, target_date, config)
    is_within_window = unlock_time <= now <= lock_time
    
    # Check if dean unlocked with timed window (10 min)
    is_dean_unlocked = False
    dean_unlock_remaining = None
    if att_session.unlocked_at and not att_session.is_locked:
        elapsed = (now - att_session.unlocked_at).total_seconds()
        remaining = max(0, 600 - elapsed)
        if remaining > 0:
            is_dean_unlocked = True
            dean_unlock_remaining = int(remaining)
        else:
            # Auto-relock: 10 min expired
            att_session.is_locked = True
            att_session.is_submitted = True
            att_session.unlocked_at = None
            att_session.save()
    
    is_locked = att_session.is_submitted or att_session.is_locked
    can_edit = (is_within_window and not is_locked) or is_dean_unlocked
    
    # Get students in this classroom
    students = StudentProfile.objects.filter(
        classroom=session.classroom
    ).select_related('user').order_by('user__first_name', 'user__last_name')
    
    if request.method == 'POST' and can_edit:
        # Process attendance submission
        for student in students:
            status = request.POST.get(f'student_{student.id}', 'P')
            AttendanceRecord.objects.update_or_create(
                attendance_session=att_session,
                student=student,
                defaults={'status': status}
            )
        
        att_session.is_submitted = True
        att_session.is_locked = True
        att_session.submitted_at = timezone.now()
        att_session.unlocked_at = None  # Clear unlock window on save
        att_session.save()
        
        messages.success(request, f"Attendance submitted successfully for {session.course.name}.")
        return redirect('teacher_schedule')
    
    # Build student list with current attendance status
    student_records = []
    for student in students:
        record = AttendanceRecord.objects.filter(
            attendance_session=att_session,
            student=student
        ).first()
        student_records.append({
            'student': student,
            'status': record.status if record else 'P',
        })
    
    return render(request, 'demo/teacher_attendance.html', {
        'session': session,
        'target_date': target_date,
        'att_session': att_session,
        'student_records': student_records,
        'can_edit': can_edit,
        'is_locked': is_locked,
        'is_within_window': is_within_window,
        'is_dean_unlocked': is_dean_unlocked,
        'dean_unlock_remaining': dean_unlock_remaining,
        'unlock_time': unlock_time,
        'lock_time': lock_time,
        'now': now,
        'config': config,
    })

@login_required
@teacher_required
def manage_assessments(request):
    """View to list and manage course assessments (quizzes, assignments, etc.)."""
    from .models import Semester
    current_sem = Semester.objects.filter(is_current=True).first()
    
    # Get courses and classrooms assigned to this teacher
    sessions = DailySession.objects.filter(teacher=request.user, course__semester=current_sem).select_related('course', 'classroom__level')
    
    assigned_data = [] # List of unique {course, classroom}
    seen_pairs = set()
    for s in sessions:
        pair = (s.course_id, s.classroom_id)
        if pair not in seen_pairs:
            assigned_data.append({'course': s.course, 'classroom': s.classroom})
            seen_pairs.add(pair)
            
    # Pre-fill from GET for "Quick Action"
    pre_course_id = request.GET.get('course_id')
    pre_classroom_id = request.GET.get('classroom_id')
    
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'create':
            name = request.POST.get('name')
            course_id = request.POST.get('course_id')
            classroom_id = request.POST.get('classroom_id')
            type = request.POST.get('type')
            max_marks = float(request.POST.get('max_marks', 0))
            description = request.POST.get('description')
            due_date = request.POST.get('due_date')
            
            # Group is only for Quiz and Assignment
            is_group = (request.POST.get('is_group') == 'on') and (type in ['QUIZ', 'ASSIGNMENT'])
            
            course_obj = Course.objects.filter(id=course_id, semester=current_sem).first()
            if not course_obj:
                messages.error(request, "Assessment must be created for a course in the active semester.")
                return redirect('manage_assessments')

            if classroom_id and not DailySession.objects.filter(
                teacher=request.user,
                course_id=course_id,
                classroom_id=classroom_id,
                course__semester=current_sem
            ).exists():
                messages.error(request, "You can only create assessments for your assigned classroom sessions in the active semester.")
                return redirect('manage_assessments')

            assessment = AssessmentSegment.objects.create(
                name=name,
                course_id=course_id,
                classroom_id=classroom_id or None,
                teacher=request.user,
                type=type,
                max_marks=max_marks,
                description=description if type not in ['MID_EXAM', 'FINAL_EXAM'] else None,
                due_date=due_date or None,
                is_group=is_group
            )
            
            # Notify students in the classroom
            if assessment.classroom:
                students = StudentProfile.objects.filter(classroom=assessment.classroom).select_related('user')
                notifications = [
                    Notification(
                        user=sp.user,
                        title=f"New Assessment: {assessment.name}",
                        purpose="ACADEMIC",
                        message=f"A new {assessment.get_type_display()} has been added for {assessment.course.name}.",
                        notification_type='ACADEMIC'
                    ) for sp in students if sp.user.is_active
                ]
                if notifications:
                    Notification.objects.bulk_create(notifications)
                    # Email Blast
                    from .utils import send_announcement_email
                    send_announcement_email(
                        user_list=[sp.user for sp in students if sp.user.is_active],
                        subject=f"New Assessment: {assessment.name}",
                        title=f"New {assessment.get_type_display()} Added",
                        body=f"A new assessment '{assessment.name}' has been added for your course {assessment.course.name} by {request.user.get_full_name() or request.user.username}.\n\nDue Date: {assessment.due_date or 'N/A'}.\nMax Marks: {assessment.max_marks}",
                        cta_url=request.build_absolute_uri(reverse('login'))
                    )
            
            messages.success(request, f"Assessment '{name}' created successfully.")

        elif action == 'edit':
            assessment_id = request.POST.get('assessment_id')
            assessment = get_object_or_404(AssessmentSegment, id=assessment_id, teacher=request.user)
            
            new_max_marks = float(request.POST.get('max_marks', 0))
            old_max_marks = float(assessment.max_marks)
            
            # Rescale grades if max marks changed
            if new_max_marks != old_max_marks and old_max_marks > 0:
                grades = Grade.objects.filter(assessment=assessment)
                for g in grades:
                    # new_score = (old_score / old_max_marks) * new_max_marks
                    g.score = (float(g.score) / old_max_marks) * new_max_marks
                    g.save()
                messages.info(request, f"Rescaled {grades.count()} student grades from {old_max_marks} to {new_max_marks}.")

            assessment.name = request.POST.get('name')
            assessment.type = request.POST.get('type')
            assessment.max_marks = new_max_marks
            assessment.description = request.POST.get('description')
            assessment.due_date = request.POST.get('due_date') or None
            # Update is_group logic
            assessment.is_group = (request.POST.get('is_group') == 'on') and (assessment.type in ['QUIZ', 'ASSIGNMENT'])
            
            assessment.save()
            messages.success(request, f"Assessment '{assessment.name}' updated.")
        elif action == 'delete':
            assessment_id = request.POST.get('assessment_id')
            AssessmentSegment.objects.filter(id=assessment_id, teacher=request.user).delete()
            messages.warning(request, "Assessment deleted.")
            
        return redirect('manage_assessments')

    assessments = AssessmentSegment.objects.filter(teacher=request.user, course__semester=current_sem).select_related('course', 'classroom')
    return render(request, 'demo/teacher_manage_assessments.html', {
        'assessments': assessments,
        'assigned_data': assigned_data,
        'types': AssessmentSegment.TYPE_CHOICES,
        'pre_course_id': pre_course_id,
        'pre_classroom_id': pre_classroom_id
    })

@login_required
@teacher_required
def enter_grades(request, assessment_id):
    """View to enter or update grades for a specific assessment, optionally filtered by submission."""
    assessment = get_object_or_404(AssessmentSegment, id=assessment_id, teacher=request.user)
    
    # Check if we are grading a specific submission/group
    submission_id = request.GET.get('submission_id')
    if submission_id:
        submission = get_object_or_404(AssessmentSubmission, id=submission_id, assessment=assessment)
        target_ids = [submission.student.id]
        if assessment.is_group:
            target_ids.extend(submission.group_members.values_list('id', flat=True))
        students = StudentProfile.objects.filter(id__in=target_ids).select_related('user', 'classroom').order_by('user__first_name', 'user__last_name')
    else:
        # Default behavior: Show students in the assessment's classroom
        if assessment.classroom:
            students = StudentProfile.objects.filter(classroom=assessment.classroom, is_graduated=False).select_related('user', 'classroom').order_by('user__first_name', 'user__last_name')
        else:
            # Fallback for old assessments without class link
            classrooms = Classroom.objects.filter(daily_sessions__course=assessment.course).distinct()
            students = StudentProfile.objects.filter(classroom__in=classrooms, is_graduated=False).select_related('user', 'classroom').order_by('user__first_name', 'user__last_name')
    
    if request.method == 'POST':
        # Re-fetch students for POST processing
        notifications = []
        for student in students:
            score = request.POST.get(f'score_{student.id}')
            feedback = request.POST.get(f'feedback_{student.id}')
            if score:
                grade, created = Grade.objects.update_or_create(
                    assessment=assessment,
                    student=student,
                    defaults={'score': score, 'feedback': feedback}
                )
                
                # Prepare notification for the student
                action_text = "posted" if created else "updated"
                notifications.append(
                    Notification(
                        user=student.user,
                        title=f"Grade {action_text.title()}: {assessment.name}",
                        purpose="ACADEMIC",
                        message=f"Your grade for '{assessment.name}' in {assessment.course.name} has been {action_text}. Score: {score}/{assessment.max_marks}.",
                        notification_type='ACADEMIC'
                    )
                )
                
        if notifications:
            Notification.objects.bulk_create(notifications)
            # Email Blast: Individualized emails for marks
            from .utils import send_announcement_email
            teacher_name = request.user.get_full_name() or request.user.username
            for n in notifications:
                # Find the score for this specific notification/student
                student_id = n.user.student_profile.id
                score = request.POST.get(f'score_{student_id}')
                if score:
                    send_announcement_email(
                        user_list=[n.user],
                        subject=f"Grade Update: {assessment.name}",
                        title="Grades Published/Updated",
                        body=f"Hello {n.user.get_full_name() or n.user.username},\n\nYour grades for '{assessment.name}' in {assessment.course.name} have been updated by {teacher_name}.\n\nYour Marks: {score} / {assessment.max_marks}\n\nPlease log in to FacultyOS to view details and feedback.",
                        cta_url=request.build_absolute_uri(reverse('login'))
                    )
            
        messages.success(request, f"Grades updated for {assessment.name}.")
        return redirect('manage_assessments')

    # Build grade list
    graded_students = []
    for student in students:
        grade = Grade.objects.filter(assessment=assessment, student=student).first()
        graded_students.append({
            'student': student,
            'score': grade.score if grade else '',
            'feedback': grade.feedback if grade else ''
        })

    return render(request, 'demo/teacher_enter_grades.html', {
        'assessment': assessment,
        'graded_students': graded_students,
        'is_filtered': bool(submission_id)
    })

@login_required
@teacher_required
def view_submissions(request, assessment_id):
    """View to review student/group submissions for an assessment, including rejection capability."""
    assessment = get_object_or_404(AssessmentSegment, id=assessment_id, teacher=request.user)
    
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'reject_submission':
            sub_id = request.POST.get('submission_id')
            comment = request.POST.get('rejection_comment')
            submission = get_object_or_404(AssessmentSubmission, id=sub_id, assessment=assessment)
            submission.status = 'REJECTED'
            submission.rejection_comment = comment
            submission.save()
            
            # Notify the submitting student
            Notification.objects.create(
                user=submission.student.user,
                title=f"Submission Rejected: {assessment.name}",
                purpose="ACADEMIC",
                message=f"Your submission for '{assessment.name}' was rejected by {request.user.get_full_name()}. Reason: {comment}",
                notification_type='ACADEMIC'
            )
            
            # Notify group members (if applicable)
            if assessment.is_group:
                group_notifications = []
                for member in submission.group_members.all():
                    if member.id != submission.student.id:
                        group_notifications.append(
                            Notification(
                                user=member.user,
                                title=f"Group Submission Rejected: {assessment.name}",
                                purpose="ACADEMIC",
                                message=f"The group submission for '{assessment.name}' was rejected. Reason: {comment}",
                                notification_type='ACADEMIC'
                            )
                        )
                if group_notifications:
                    Notification.objects.bulk_create(group_notifications)
                
            # Email Blast for Rejection
            from .utils import send_announcement_email
            rej_users = [submission.student.user]
            if assessment.is_group:
                rej_users.extend([m.user for m in submission.group_members.all()])
            
            send_announcement_email(
                user_list=rej_users,
                subject=f"Submission Rejected: {assessment.name}",
                title="Action Required: Submission Rejected",
                body=f"Your submission for '{assessment.name}' was rejected by {request.user.get_full_name() or request.user.username}.\n\nReason: {comment}\n\nPlease review the feedback and resubmit if necessary.",
                cta_url=request.build_absolute_uri(reverse('login'))
            )
            
            messages.warning(request, f"Submission from {submission.student.user.get_full_name()} has been rejected.")
            return redirect('view_submissions', assessment_id=assessment.id)

    all_subs = AssessmentSubmission.objects.filter(assessment=assessment).select_related('student__user').prefetch_related('group_members__user', 'files').order_by('-submitted_at')
    
    active_submissions = [s for s in all_subs if s.status != 'REJECTED']
    rejected_submissions = [s for s in all_subs if s.status == 'REJECTED']
    
    return render(request, 'demo/teacher_view_submissions.html', {
        'assessment': assessment,
        'active_submissions': active_submissions,
        'rejected_submissions': rejected_submissions,
        'total_count': len(all_subs)
    })
    
@login_required
@teacher_required
def view_class_grades(request, course_id, classroom_id):
    """Aggregated 4-column report for a specific course and classroom."""
    from .models import AssessmentSegment, Grade, StudentProfile, Classroom, Course
    
    course = get_object_or_404(Course, id=course_id)
    classroom = get_object_or_404(Classroom, id=classroom_id)
    
    # Get all assessments for this class/course
    assessments = AssessmentSegment.objects.filter(
        course=course, 
        classroom=classroom
    ).order_by('type', 'created_at')
    
    students = StudentProfile.objects.filter(classroom=classroom, is_graduated=False).select_related('user')
    
    report_data = []
    for student in students:
        quiz_assign_score = 0
        mid_score = 0
        final_score = 0
        
        # Get grades for this student
        student_grades = Grade.objects.filter(student=student, assessment__in=assessments).select_related('assessment')
        
        for g in student_grades:
            if g.assessment.type in ['QUIZ', 'ASSIGNMENT']:
                quiz_assign_score += float(g.score)
            elif g.assessment.type == 'MID_EXAM':
                mid_score += float(g.score)
            elif g.assessment.type == 'FINAL_EXAM':
                final_score += float(g.score)
        
        total = quiz_assign_score + mid_score + final_score
        
        report_data.append({
            'student': student,
            'quiz_assign': quiz_assign_score,
            'mid': mid_score,
            'final': final_score,
            'total': total
        })

    return render(request, 'demo/teacher_class_grades.html', {
        'course': course,
        'classroom': classroom,
        'report_data': report_data
    })

@login_required
@teacher_required
def manage_outlines(request):
    """List all courses the teacher is assigned to."""
    relevant_sessions = DailySession.objects.filter(teacher=request.user)
    courses = Course.objects.filter(id__in=relevant_sessions.values('course')).distinct()
    
    return render(request, 'demo/manage_outlines.html', {
        'courses': courses
    })

@login_required
@teacher_required
def edit_outline(request, course_id):
    """Create or edit the main outline and manage documents for a course."""
    course = get_object_or_404(Course, id=course_id)
    
    # Permission check: Teacher must be assigned to this course
    if not DailySession.objects.filter(teacher=request.user, course=course).exists() and request.user.role != 'DEVELOPER':
        messages.error(request, "You are not assigned to this course.")
        return redirect('manage_outlines')
        
    outline, created = CourseOutline.objects.get_or_create(course=course)
    
    if request.method == 'POST':
        action = request.POST.get('action')
        
        if action == 'save_all':
            # Update Text Fields
            outline.description = request.POST.get('description')
            outline.objectives = request.POST.get('objectives')
            outline.materials = request.POST.get('materials')
            outline.save()
            
            # Process File Uploads
            files = request.FILES.getlist('documents')
            for f in files:
                CourseDocument.objects.create(
                    outline=outline,
                    file=f,
                    title=f.name
                )
            
            if files:
                messages.success(request, f"Curriculum updated and {len(files)} document(s) uploaded.")
            else:
                messages.success(request, "Curriculum information updated.")
            
        elif action == 'delete_doc':
            doc_id = request.POST.get('doc_id')
            doc = get_object_or_404(CourseDocument, id=doc_id, outline=outline)
            doc.file.delete() # Remove from storage
            doc.delete()
            messages.success(request, "Document removed.")

        return redirect('edit_outline', course_id=course.id)
        
    documents = outline.documents.all().order_by('-uploaded_at')
    return render(request, 'demo/edit_outline.html', {
        'course': course,
        'outline': outline,
        'documents': documents
    })


@login_required
@teacher_required
def teacher_course_review(request):
    """Course-level performance analytics for a teacher's own courses/classrooms."""
    from django.db.models import Sum

    sessions = DailySession.objects.filter(teacher=request.user).select_related('course', 'classroom').order_by('course__name')
    seen = set()
    combos = []
    for s in sessions:
        key = (s.course_id, s.classroom_id)
        if key not in seen:
            seen.add(key)
            combos.append({'course': s.course, 'classroom': s.classroom})

    selected_course_id = request.GET.get('course_id')
    selected_classroom_id = request.GET.get('classroom_id')
    course_review = None

    if selected_course_id and selected_classroom_id:
        try:
            selected_course = Course.objects.get(id=selected_course_id)
            selected_classroom = Classroom.objects.get(id=selected_classroom_id)
        except (Course.DoesNotExist, Classroom.DoesNotExist):
            selected_course = selected_classroom = None

        if selected_course and selected_classroom:
            if DailySession.objects.filter(teacher=request.user, course=selected_course, classroom=selected_classroom).exists():
                assessments = AssessmentSegment.objects.filter(
                    course=selected_course,
                    classroom=selected_classroom,
                    teacher=request.user
                )
                total_max = float(sum(a.max_marks for a in assessments))
                passing_threshold = total_max / 2 if total_max > 0 else 0

                students = StudentProfile.objects.filter(classroom=selected_classroom, is_graduated=False).select_related('user')

                student_totals = []
                for student in students:
                    earned = Grade.objects.filter(
                        student=student,
                        assessment__in=assessments
                    ).aggregate(total=Sum('score'))['total'] or 0
                    student_totals.append({
                        'student': student,
                        'earned': float(earned),
                        'percentage': round(float(earned) / total_max * 100, 1) if total_max > 0 else 0,
                    })

                student_totals.sort(key=lambda x: x['earned'], reverse=True)

                total_students = len(student_totals)
                passed = [s for s in student_totals if s['earned'] >= passing_threshold]
                failed = [s for s in student_totals if s['earned'] < passing_threshold]
                avg_score = round(sum(s['earned'] for s in student_totals) / total_students, 1) if total_students > 0 else 0
                avg_percentage = round(avg_score / total_max * 100, 1) if total_max > 0 else 0

                course_review = {
                    'course': selected_course,
                    'classroom': selected_classroom,
                    'total_max': total_max,
                    'passing_threshold': passing_threshold,
                    'total_students': total_students,
                    'passed_count': len(passed),
                    'failed_count': len(failed),
                    'avg_score': avg_score,
                    'avg_percentage': avg_percentage,
                    'top10': student_totals[:10],
                    'failed_students': failed,
                    'assessment_count': assessments.count(),
                }

    return render(request, 'demo/teacher_course_review.html', {
        'combos': combos,
        'course_review': course_review,
        'selected_course_id': selected_course_id,
        'selected_classroom_id': selected_classroom_id,
    })
@login_required
def staff_mark_attendance(request):
    """View for staff to mark their attendance with schedule and time validation."""
    if request.user.role == 'STUDENT':
        messages.error(request, "Students cannot use this feature.")
        return redirect('dashboard')
        
    config = SystemConfiguration.objects.first()
    if not config or not config.latitude or not config.longitude:
        messages.error(request, "Campus location is not configured. Please contact the System Developer.")
        return redirect('dashboard')

    # Get attendance status and windows
    status, start_time, normal_end_time, late_end_time, first_session = get_attendance_status_for_time(request.user)
    
    # Check if teacher has classes today
    has_class_today = teacher_has_class_today(request.user)
    
    # Get attendance record for current shift window (not whole day)
    tz = pytz.timezone('Asia/Riyadh')
    today = timezone.now().astimezone(tz).date()
    day_code = get_day_code_from_date(today)
    todays_sessions = DailySession.objects.filter(
        teacher=request.user,
        day_of_week=day_code
    ).select_related('course', 'classroom').order_by('start_time', 'session_number')

    existing_record = None
    if first_session:
        shift_start_dt = tz.localize(datetime.combine(today, first_session.start_time))
        shift_window_start = shift_start_dt - timedelta(minutes=config.staff_attendance_start_buffer)
        shift_window_end = shift_start_dt + timedelta(minutes=config.staff_attendance_late_end)
        existing_record = StaffAttendanceRecord.objects.filter(
            user=request.user,
            status__in=['PRESENT', 'LATE'],
            timestamp__range=(shift_window_start, shift_window_end)
        ).first()

    if request.method == 'POST':
        # Validate schedule and time windows
        if not has_class_today:
            return JsonResponse({'success': False, 'message': 'You do not have any classes scheduled for today.'})
        
        if status == 'NOT_STARTED':
            return JsonResponse({'success': False, 'message': f'Attendance has not started yet. It will open at {start_time.strftime("%I:%M %p")}.'})
        
        if status == 'CLOSED':
            return JsonResponse({'success': False, 'message': 'Attendance period has closed for today.'})
        
        # Check if already marked
        if existing_record:
            return JsonResponse({'success': False, 'message': 'You have already marked attendance for this shift window.'})
        
        # Process attendance marking
        try:
            data = json.loads(request.body)
            user_lat = data.get('latitude')
            user_lng = data.get('longitude')
            
            if not user_lat or not user_lng:
                return JsonResponse({'success': False, 'message': 'Location coordinates missing.'})

            distance = calculate_distance(user_lat, user_lng, config.latitude, config.longitude)
            
            # Square geofence check (2000m x 2000m centered on campus)
            if not is_within_square_geofence(user_lat, user_lng, config.latitude, config.longitude, half_side_m=1000):
                # Keep failed attempts for dean visibility in staff attendance log.
                StaffAttendanceRecord.objects.create(
                    user=request.user,
                    latitude=user_lat,
                    longitude=user_lng,
                    distance=distance,
                    status='OUT_OF_RANGE'
                )
                return JsonResponse({'success': False, 'message': f'You are outside the campus zone ({round(distance)}m from center). This attempt was logged.'})
            
            # Determine attendance status based on time
            attendance_status = 'LATE' if status == 'LATE' else 'PRESENT'
            
            # Create record
            StaffAttendanceRecord.objects.create(
                user=request.user,
                latitude=user_lat,
                longitude=user_lng,
                distance=distance,
                status=attendance_status
            )
            
            status_message = 'marked successfully' if attendance_status == 'PRESENT' else 'marked as late'
            return JsonResponse({'success': True, 'message': f'Attendance {status_message}!'})
                
        except Exception as e:
            return JsonResponse({'success': False, 'message': str(e)})

    # Prepare context for template
    context = {
        'status': status,
        'has_class_today': has_class_today,
        'start_time': start_time,
        'normal_end_time': normal_end_time,
        'late_end_time': late_end_time,
        'first_session': first_session,
        'todays_sessions': todays_sessions,
        'existing_record': existing_record,
        'sys_config': config,
    }
    
    # Add status messages for template
    if status == 'NO_SCHEDULE':
        context['status_message'] = 'You do not have any classes scheduled for today.'
        context['status_type'] = 'info'
    elif status == 'NOT_STARTED':
        time_diff = start_time - timezone.now().astimezone(tz)
        hours, remainder = divmod(int(time_diff.total_seconds()), 3600)
        minutes, _ = divmod(remainder, 60)
        if hours > 0:
            time_str = f"{hours}h {minutes}m"
        else:
            time_str = f"{minutes}m"
        context['status_message'] = f'Attendance will open at {start_time.strftime("%I:%M %p")} ({time_str} from now).'
        context['status_type'] = 'warning'
    elif status == 'NORMAL':
        context['status_message'] = f'Attendance is open! Normal period ends at {normal_end_time.strftime("%I:%M %p")}.'
        context['status_type'] = 'success'
    elif status == 'LATE':
        context['status_message'] = f'Late attendance period. Closes at {late_end_time.strftime("%I:%M %p")}.'
        context['status_type'] = 'warning'
    elif status == 'CLOSED':
        context['status_message'] = 'Attendance period has closed for today.'
        context['status_type'] = 'danger'
    
    return render(request, 'demo/staff_mark_attendance.html', context)

@login_required
def staff_my_attendance(request):
    """View for any staff member (Teacher, Assistant Dean, etc.) to see their own check-in/out history."""
    if request.user.role == 'STUDENT':
        messages.error(request, "Access restricted.")
        return redirect('dashboard')
        
    records = StaffAttendanceRecord.objects.filter(user=request.user).order_by('-timestamp')
    
    return render(request, 'demo/staff_my_attendance.html', {
        'records': records,
        'header_title': 'My Attendance History'
    })
