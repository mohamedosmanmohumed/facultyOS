from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction, IntegrityError, models
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from datetime import datetime, timedelta
import math
import pytz
from .models import User, Level, Classroom, StudentProfile, Department, SystemConfiguration, Semester, Course, DailySession, ExamSession, AttendanceSession, AttendanceRecord, AttendanceUnlockRequest, Notification, CourseOutline, CourseDocument, StaffAttendanceRecord, GlobalAttendanceSuspension, AssistantDeanPermission, SemesterLevel, ShiftRequest
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.worksheet.datavalidation import DataValidation

def has_assistant_permission(user, permission_name):
    if user.role == 'DEAN':
        return True
    if user.role == 'ASSISTANCE_DEAN':
        try:
            perms = user.assistant_dean_permissions
            return getattr(perms, permission_name, False)
        except AssistantDeanPermission.DoesNotExist:
            return False
    return False

def dean_required(view_func):
    def wrapper(request, *args, **kwargs):
        if request.user.is_authenticated and request.user.role in ['DEAN', 'ASSISTANCE_DEAN']:
            # For Assistant Deans, we'll check specific permissions within the views themselves
            # or use a more specific decorator if needed. 
            # This base decorator now allows both roles to enter the "Dean Area".
            return view_func(request, *args, **kwargs)
        messages.error(request, "Access denied. Dean privileges required.")
        return redirect('dashboard')
    return wrapper

@login_required
@dean_required
def manage_assistant_permissions(request):
    if request.user.role != 'DEAN':
        messages.error(request, "Only the Dean can manage permissions.")
        return redirect('dean_dashboard')
        
    from .models import AssistantDeanPermission
    assistants = User.objects.filter(role='ASSISTANCE_DEAN')
    
    # Ensure every assistant has a permission record
    for assistant in assistants:
        if not hasattr(assistant, 'assistant_dean_permissions'):
            AssistantDeanPermission.objects.get_or_create(user=assistant)
    
    if request.method == 'POST':
        assistant_id = request.POST.get('assistant_id')
        assistant = get_object_or_404(User, id=assistant_id, role='ASSISTANCE_DEAN')
        perms = assistant.assistant_dean_permissions
        
        # User & Staff Management
        perms.can_manage_users = 'can_manage_users' in request.POST
        perms.can_manage_staff = 'can_manage_staff' in request.POST
        perms.can_reset_password = 'can_reset_password' in request.POST
        
        # Students & Graduates
        perms.can_manage_levels = 'can_manage_levels' in request.POST
        perms.can_manage_classes = 'can_manage_classes' in request.POST
        perms.can_manage_students = 'can_manage_students' in request.POST
        perms.can_manage_analytics = 'can_manage_analytics' in request.POST
        perms.can_manage_graduates = 'can_manage_graduates' in request.POST
        perms.can_manage_assessments = 'can_manage_assessments' in request.POST
        
        # Academic Operations
        perms.can_manage_academic_config = 'can_manage_academic_config' in request.POST
        perms.can_manage_courses = 'can_manage_courses' in request.POST
        perms.can_manage_timetable = 'can_manage_timetable' in request.POST
        perms.can_manage_exams = 'can_manage_exams' in request.POST
        
        # Attendance
        perms.can_manage_attendance = 'can_manage_attendance' in request.POST
        perms.can_unlock_attendance = 'can_unlock_attendance' in request.POST
        
        # System
        perms.can_send_notifications = 'can_send_notifications' in request.POST
        perms.can_manage_finances = 'can_manage_finances' in request.POST
        perms.can_manage_settings = 'can_manage_settings' in request.POST
        perms.save()
        
        messages.success(request, f"Permissions updated for {assistant.get_full_name() or assistant.username}")
        return redirect('manage_assistant_permissions')
        
    return render(request, 'demo/manage_assistant_permissions.html', {
        'assistants': assistants
    })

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
    r = 6371000 # Radius of earth in meters. Use 3956 for miles
    return c * r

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

@login_required
def mark_attendance_scan(request):
    if request.user.role == 'STUDENT':
        messages.error(request, "Students cannot use this feature.")
        return redirect('dashboard')
        
    config = SystemConfiguration.objects.first()
    if not config or not config.latitude or not config.longitude:
        messages.error(request, "Campus location is not configured. Please contact the System Developer.")
        return redirect('dashboard')

    # Import the helper functions from views_teacher
    from demo.views_teacher import teacher_has_class_today, get_attendance_status_for_time, get_day_code_from_date
    import pytz
    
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
        
        import json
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
        'sys_config': config,
        'status': status,
        'has_class_today': has_class_today,
        'start_time': start_time,
        'normal_end_time': normal_end_time,
        'late_end_time': late_end_time,
        'first_session': first_session,
        'todays_sessions': todays_sessions,
        'existing_record': existing_record,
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
    
    return render(request, 'demo/mark_attendance_scan.html', context)

@login_required
@dean_required
def dean_dashboard(request):
    from django.utils import timezone as tz
    from datetime import date, timedelta
    
    config = SystemConfiguration.objects.first()
    current_semester = Semester.objects.filter(is_current=True).first()
    
    is_almost_ended = False
    if current_semester and current_semester.start_date and current_semester.duration_months:
        end_date = current_semester.start_date + timedelta(days=current_semester.duration_months * 30)
        if date.today() >= (end_date - timedelta(days=10)):
            is_almost_ended = True

    stats = {
        'total_students': StudentProfile.objects.count(),
        'total_classes': Classroom.objects.count(),
        'total_levels': Level.objects.count(),
    }
    
    # Missed attendance today
    today = tz.localdate()
    now = tz.now()
    day_map = {5: 'SAT', 6: 'SUN', 0: 'MON', 1: 'TUE', 2: 'WED', 3: 'THU', 4: 'FRI'}
    today_code = day_map.get(today.weekday(), '')
    
    # Find sessions that should have had attendance taken today (session end_time + 10 min has passed)
    import pytz
    riyadh_tz = pytz.timezone('Asia/Riyadh')
    
    missed_sessions = []
    today_sessions = DailySession.objects.filter(day_of_week=today_code).select_related('course', 'teacher', 'classroom')
    for session in today_sessions:
        from datetime import datetime
        session_end = riyadh_tz.localize(datetime.combine(today, session.end_time))
        lock_time = session_end + timedelta(minutes=10)
        
        if now > lock_time:
            # Check if attendance was taken
            att_exists = AttendanceSession.objects.filter(
                daily_session=session,
                date=today,
                is_submitted=True
            ).exists()
            
            if not att_exists:
                missed_sessions.append({
                    'session': session,
                    'teacher_name': session.teacher.get_full_name() or session.teacher.username,
                    'course_name': session.course.name,
                    'classroom_name': session.classroom.name,
                    'time': f"{session.start_time.strftime('%H:%M')} - {session.end_time.strftime('%H:%M')}",
                })
    
    # Global Freeze Status
    active_global_freeze = GlobalAttendanceSuspension.objects.filter(end_date__isnull=True).first()
    is_globally_frozen = active_global_freeze is not None
    
    # 2. Get pending unlock requests
    pending_unlock_requests = AttendanceUnlockRequest.objects.filter(status='PENDING').select_related('teacher', 'daily_session', 'daily_session__course').order_by('-created_at')

    return render(request, 'demo/dean_dashboard.html', {
        'stats': stats,
        'missed_sessions': missed_sessions,
        'is_almost_ended': is_almost_ended,
        'pending_unlock_requests': pending_unlock_requests,
        'is_globally_frozen': is_globally_frozen,
        'active_global_freeze': active_global_freeze,
        'sys_config': config,
        'current_semester': current_semester,
        'missed_sessions': missed_sessions,
        'pending_unlock_requests': pending_unlock_requests,
    })

@login_required
@dean_required
def manage_levels(request):
    if not has_assistant_permission(request.user, 'can_manage_levels'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dean_dashboard')
        
    if request.method == 'POST':
        name = request.POST.get('name')
        Level.objects.create(name=name)
        messages.success(request, f"Level '{name}' created successfully!")
        return redirect('manage_levels')
    
    levels = Level.objects.all()
    return render(request, 'demo/manage_levels.html', {'levels': levels})

@login_required
@dean_required
def manage_classes(request):
    if not has_assistant_permission(request.user, 'can_manage_classes'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dean_dashboard')
        
    if request.method == 'POST':
        name = request.POST.get('name')
        level_id = request.POST.get('level')
        shift = request.POST.get('shift')
        
        level = Level.objects.get(id=level_id)
        Classroom.objects.create(name=name, level=level, shift=shift)
        messages.success(request, f"Class '{name}' registered for {shift} shift!")
        return redirect('manage_classes')
    
    classes = Classroom.objects.all().select_related('level')
    levels = Level.objects.all()
    shifts = Classroom.SHIFT_CHOICES
    return render(request, 'demo/manage_classes.html', {
        'classes': classes,
        'levels': levels,
        'shifts': shifts
    })

@login_required
@dean_required
def register_student(request):
    if not has_assistant_permission(request.user, 'can_manage_students'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dean_dashboard')
        
    if request.method == 'POST':
        student_id = request.POST.get('student_id').strip()
        fullname = request.POST.get('fullname')
        dept_id = request.POST.get('department')
        class_id = request.POST.get('classroom')
        
        if User.objects.filter(username=student_id).exists():
            messages.error(request, "Student ID (username) already exists.")
            return redirect('register_student')
            
        # Create User
        # Credentials: username=id, password=id123
        username = student_id
        password = f"{student_id}123"
        
        user = User.objects.create_user(
            username=username,
            password=password,
            first_name=fullname,
            role='STUDENT'
        )
        user.must_change_password = True
        user.save()
        
        # Create Profile
        dept = Department.objects.get(id=dept_id)
        classroom = Classroom.objects.get(id=class_id)
        
        StudentProfile.objects.create(
            user=user,
            student_id=student_id,
            department=dept,
            classroom=classroom
        )
        
        messages.success(request, f"Student {fullname} registered! Username: {username}, Password: {password}")
        return redirect('register_student')
    
    departments = Department.objects.all()
    classrooms = Classroom.objects.all().select_related('level')
    return render(request, 'demo/register_student.html', {
        'departments': departments,
        'classrooms': classrooms
    })

@login_required
@dean_required
def download_student_template(request):
    if not has_assistant_permission(request.user, 'can_manage_students'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dean_dashboard')
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Student Registration"
    
    # Headers
    headers = ["Student ID", "Full Name", "Department Code", "Level Name", "Class Name", "Shift"]
    ws.append(headers)
    
    # Professional Styling
    header_fill = PatternFill(start_color="4F46E5", end_color="4F46E5", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=12)
    thin_border = Border(
        left=Side(style='thin'), 
        right=Side(style='thin'), 
        top=Side(style='thin'), 
        bottom=Side(style='thin')
    )
    
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = thin_border

    # Sample Data
    sample_data = ["STU2026001", "John Doe", "CS", "Level 1", "CS-1A", "MORNING"]
    ws.append(sample_data)
    
    # Fetch Data for Dropdowns
    dept_codes = ",".join(Department.objects.values_list('code', flat=True))
    level_names = ",".join(Level.objects.values_list('name', flat=True))
    class_names = ",".join(Classroom.objects.values_list('name', flat=True).distinct())
    shifts = ",".join([s[0] for s in Classroom.SHIFT_CHOICES])

    # Dept Validation (C column)
    if dept_codes:
        dv_dept = DataValidation(type="list", formula1=f'"{dept_codes}"', allow_blank=True)
        ws.add_data_validation(dv_dept)
        dv_dept.add("C2:C500")

    # Level Validation (D column)
    if level_names:
        dv_level = DataValidation(type="list", formula1=f'"{level_names}"', allow_blank=True)
        ws.add_data_validation(dv_level)
        dv_level.add("D2:D500")

    # Class Validation (E column)
    if class_names:
        dv_class = DataValidation(type="list", formula1=f'"{class_names}"', allow_blank=True)
        ws.add_data_validation(dv_class)
        dv_class.add("E2:E500")

    # Shift Validation (F column)
    if shifts:
        dv_shift = DataValidation(type="list", formula1=f'"{shifts}"', allow_blank=True)
        ws.add_data_validation(dv_shift)
        dv_shift.add("F2:F500")

    # Column Widths
    for col in ws.columns:
        max_length = 0
        column = col[0].column_letter
        for cell in col:
            try:
                if len(str(cell.value)) > max_length:
                    max_length = len(str(cell.value))
            except: pass
        ws.column_dimensions[column].width = max_length + 5

    response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = 'attachment; filename=student_registration_template.xlsx'
    wb.save(response)
    return response

@login_required
@dean_required
def bulk_register_students(request):
    if not has_assistant_permission(request.user, 'can_manage_students'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dean_dashboard')
    if request.method == 'POST' and request.FILES.get('excel_file'):
        excel_file = request.FILES['excel_file']
        
        try:
            wb = openpyxl.load_workbook(excel_file)
            ws = wb.active
            rows = list(ws.iter_rows(min_row=2, values_only=True))
            
            success_count = 0
            error_details = []
            
            with transaction.atomic():
                for idx, row in enumerate(rows, start=2):
                    if not any(row): continue # Skip empty rows
                    
                    try:
                        student_id, fullname, dept_code, level_name, class_name, shift = row
                        
                        if not student_id or not fullname:
                            error_details.append(f"Row {idx}: Missing ID or Name")
                            continue
                            
                        if User.objects.filter(username=student_id).exists():
                            error_details.append(f"Row {idx}: ID '{student_id}' already exists")
                            continue
                            
                        dept = Department.objects.filter(code=dept_code).first()
                        if not dept:
                            error_details.append(f"Row {idx}: Department '{dept_code}' not found")
                            continue
                            
                        classroom = Classroom.objects.filter(name=class_name, level__name=level_name, shift=shift).first()
                        if not classroom:
                            error_details.append(f"Row {idx}: Class '{class_name}' for {shift} in {level_name} not found")
                            continue
                            
                        # Create Student
                        user = User.objects.create_user(
                            username=student_id,
                            password=f"{student_id}123",
                            first_name=fullname,
                            role='STUDENT'
                        )
                        user.must_change_password = True
                        user.save()
                        
                        StudentProfile.objects.create(
                            user=user,
                            student_id=student_id,
                            department=dept,
                            classroom=classroom
                        )
                        success_count += 1
                        
                    except Exception as e:
                        error_details.append(f"Row {idx}: Error - {str(e)}")

            if success_count > 0:
                messages.success(request, f"Successfully registered {success_count} students!")
            if error_details:
                for error in error_details[:5]:
                    messages.error(request, error)
                if len(error_details) > 5:
                    messages.error(request, f"...and {len(error_details)-5} more errors.")
                    
        except Exception as e:
            messages.error(request, f"Generic error processing file: {str(e)}")
            
        return redirect('register_student')
        
    messages.error(request, "No file uploaded or invalid request.")
    return redirect('register_student')

@login_required
@dean_required
def student_list(request):
    if not has_assistant_permission(request.user, 'can_manage_students'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dean_dashboard')
        
    # Meta-data for filters
    departments = Department.objects.all()
    levels = Level.objects.all()
    shifts = Classroom.SHIFT_CHOICES
    
    # Get filters from query params
    search_query = request.GET.get('search', '').strip()
    dept_id = request.GET.get('department')
    level_id = request.GET.get('level')
    shift = request.GET.get('shift')
    status = request.GET.get('status')
    
    students = StudentProfile.objects.select_related('user', 'department', 'classroom', 'classroom__level').all()
    
    # Apply Filtering
    if search_query:
        students = students.filter(
            models.Q(user__first_name__icontains=search_query) |
            models.Q(user__last_name__icontains=search_query) |
            models.Q(student_id__icontains=search_query)
        )
        
    if dept_id:
        students = students.filter(department_id=dept_id)
        
    if level_id:
        students = students.filter(classroom__level_id=level_id)
        
    if shift:
        students = students.filter(classroom__shift=shift)
        
    if status == 'active':
        students = students.filter(user__must_change_password=False)
    elif status == 'pending':
        students = students.filter(user__must_change_password=True)
        
    return render(request, 'demo/student_list.html', {
        'students': students,
        'departments': departments,
        'levels': levels,
        'shifts': shifts,
        'search_query': search_query,
        'selected_dept': dept_id,
        'selected_level': level_id,
        'selected_shift': shift,
        'selected_status': status,
        'total_students_count': StudentProfile.objects.count()
    })

@login_required
@dean_required
def manage_staff(request):
    if not has_assistant_permission(request.user, 'can_manage_staff'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dean_dashboard')
        
    if request.method == 'POST':
        username = request.POST.get('username').strip()
        fullname = request.POST.get('fullname')
        role = request.POST.get('role')
        phone = request.POST.get('phone')
        
        if User.objects.filter(username=username).exists():
            messages.error(request, f"Username '{username}' already exists.")
        else:
            password = f"{username}123"
            user = User.objects.create_user(
                username=username,
                password=password,
                first_name=fullname,
                role=role,
                phone=phone
            )
            user.must_change_password = True
            user.save()
            messages.success(request, f"Staff '{fullname}' registered as {role}! Password: {password}")
        return redirect('manage_staff')

    staff = User.objects.filter(role__in=['TEACHER', 'ASSISTANCE_DEAN']).order_by('-date_joined')
    return render(request, 'demo/manage_staff.html', {'staff': staff})

def perform_promotion():
    """Logic to transition students to the next level based on level order.
    Progression: Freshman → Sophomore → Junior → Senior → Graduated/Deactivated
    """
    from .models import Level, Classroom, StudentProfile
    
    # Define the level progression order
    level_order = {
        'Freshman': 1,
        'Sophomore': 2, 
        'Junior': 3,
        'Senior': 4
    }
    
    # Ensure levels have correct order values
    for level_name, order in level_order.items():
        Level.objects.filter(name=level_name).update(order=order)
    
    levels = list(Level.objects.all().order_by('order'))
    if not levels:
        return 0, 0

    students = StudentProfile.objects.filter(is_graduated=False).select_related('classroom__level', 'user')
    promo_count = 0
    grad_count = 0
    
    for student in students:
        current_level = student.classroom.level
        
        # Find next level based on order
        next_level = Level.objects.filter(order__gt=current_level.order).order_by('order').first()
        
        if not next_level:
            # Student is at the highest level (Senior) → Graduate and Deactivate
            student.is_graduated = True
            student.save()
            
            # Deactivate the user account
            if student.user.is_active:
                student.user.is_active = False
                student.user.save(update_fields=['is_active'])
            
            grad_count += 1
            continue
            
        # Student has a next level → Promote them
        # Try to find matching classroom in next level with same shift
        target_classroom = Classroom.objects.filter(
            level=next_level, 
            shift=student.classroom.shift
        ).first()
        
        if target_classroom:
            student.classroom = target_classroom
            student.save()
            promo_count += 1
            
    return promo_count, grad_count

@login_required
def manage_graduates(request):
    if not has_assistant_permission(request.user, 'can_manage_graduates'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dashboard')
        
    from .models import StudentProfile
    if request.method == 'POST':
        action = request.POST.get('action')
        student_pk = request.POST.get('student_id')
        profile = StudentProfile.objects.get(id=student_pk)
        if action == 'deactivate':
            profile.user.is_active = False
            profile.user.save()
            messages.success(request, f"Student {profile.user.get_full_name()} deactivated.")
        elif action == 'reactivate':
            profile.user.is_active = True
            profile.user.save()
            messages.success(request, f"Student {profile.user.get_full_name()} reactivated.")
        return redirect('manage_graduates')

    students = StudentProfile.objects.filter(is_graduated=True).select_related('user', 'department', 'classroom__level')
    return render(request, 'demo/manage_graduates.html', {'students': students})

@login_required
@dean_required
def academic_config(request):
    if not has_assistant_permission(request.user, 'can_manage_academic_config'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dean_dashboard')
        
    config = SystemConfiguration.objects.first()
    if not config:
        config = SystemConfiguration.objects.create()
        
    semesters = Semester.objects.all().order_by('-created_at')
    current_sem = semesters.filter(is_current=True).first()

    # Logic for "Almost Ended" notification
    is_almost_ended = False
    if current_sem and current_sem.start_date and current_sem.duration_months:
        from datetime import date, timedelta
        end_date = current_sem.start_date + timedelta(days=current_sem.duration_months * 30)
        if date.today() >= (end_date - timedelta(days=10)):
            is_almost_ended = True

    if request.method == 'POST':
        action = request.POST.get('action')
        
        if action == 'add_semester':
            name = request.POST.get('name')
            year = request.POST.get('academic_year')
            start_date = request.POST.get('start_date')
            duration = request.POST.get('duration_months', 4)
            if year != config.academic_year:
                messages.error(request, f"Semester year must match active academic year ({config.academic_year}).")
            elif Semester.objects.filter(name=name, academic_year=year).exists():
                messages.error(request, f"Semester '{name}' already exists in {year}.")
            else:
                Semester.objects.create(
                    name=name,
                    academic_year=year,
                    start_date=start_date,
                    duration_months=duration,
                    is_current=(not semesters.exists()) # Set as current if it's the first one
                )
                messages.success(request, f"Semester '{name}' added successfully!")
            
        elif action == 'set_current_semester':
            sem_id = request.POST.get('semester_id')
            sem = Semester.objects.filter(id=sem_id).first()
            if not sem:
                messages.error(request, "Semester not found.")
            elif sem.academic_year != config.academic_year:
                messages.error(request, f"Cannot set a semester from another academic year. Active year is {config.academic_year}.")
            else:
                # Ensure only one is current (though the model save also handles this)
                Semester.objects.all().update(is_current=False)
                Semester.objects.filter(id=sem_id).update(is_current=True)
                messages.success(request, f"'{sem.name}' is now the current semester.")
            
        elif action == 'end_semester':
            sem_id = request.POST.get('semester_id')
            semester = get_object_or_404(Semester, id=sem_id)
            
            # Set the main semester as ended
            semester.is_current = False
            semester.end_date = timezone.localdate()
            semester.save()
            
            # Check if there are any Freshman levels with custom end dates
            freshman_semester_levels = SemesterLevel.objects.filter(
                semester=semester,
                level__name__icontains='freshman',
                is_active=True
            )
            
            # For Freshman levels, only end if their custom end date has passed
            # or if they don't have a custom end date (fall back to semester end)
            today = timezone.localdate()
            for sl in freshman_semester_levels:
                if sl.custom_end_date:
                    if sl.custom_end_date <= today:
                        # Freshman semester should end too
                        sl.is_active = False
                        sl.save()
                    else:
                        # Freshman semester continues even though main semester ended
                        messages.info(request, f"Freshman level continues until {sl.custom_end_date} (custom schedule)")
                else:
                    # No custom end date, end with main semester
                    sl.is_active = False
                    sl.save()
            
            messages.warning(request, "Semester has been closed. Attendance and grading for this term are now finalized.")
            
        elif action == 'delete_semester':
            sem_id = request.POST.get('semester_id')
            sem = Semester.objects.filter(id=sem_id).first()
            if not sem:
                messages.error(request, "Semester not found.")
            else:
                has_data = (
                    Course.objects.filter(semester=sem).exists() or
                    ExamSession.objects.filter(semester=sem).exists()
                )
                if has_data:
                    messages.error(request, "Cannot delete a semester that already contains academic data.")
                else:
                    sem.delete()
                    messages.warning(request, "Semester deleted.")

        elif action == 'save_advanced_settings':
            if current_sem:
                current_sem.mid_exam_start = request.POST.get('mid_exam_start') or None
                current_sem.mid_exam_end = request.POST.get('mid_exam_end') or None
                current_sem.final_exam_start = request.POST.get('final_exam_start') or None
                current_sem.final_exam_end = request.POST.get('final_exam_end') or None
                current_sem.save()
                messages.success(request, f"Exam dates updated for {current_sem.name}!")
            else:
                messages.error(request, "No current semester selected to update exam dates.")
            
        elif action == 'start_year':
            old_year = config.academic_year
            year = request.POST.get('academic_year')
            start_date = request.POST.get('start_date')
            promote = request.POST.get('promote_students') == 'on'
            
            config.academic_year = year
            config.academic_year_start = start_date
            config.academic_year_status = 'OPEN'
            config.is_holiday = False
            config.save()
            
            promo_count = 0
            grad_count = 0
            # On real academic-year rollover, always run promotion/deactivation.
            if year and year != old_year:
                promo_count, grad_count = perform_promotion()
            elif promote:
                promo_count, grad_count = perform_promotion()
            
            msg = f"Academic Year {year} started!"
            if promote:
                msg += f" {promo_count} students promoted, {grad_count} students graduated."
            messages.success(request, msg)
            
        elif action == 'end_year':
            config.academic_year_status = 'ENDED'
            config.is_holiday = True
            config.save()
            
            # Handle current semester ending with Freshman logic
            current_sem = Semester.objects.filter(is_current=True).first()
            if current_sem:
                # Set the main semester as ended
                current_sem.is_current = False
                current_sem.end_date = timezone.localdate()
                current_sem.save()
                
                # Check if there are any Freshman levels with custom end dates
                freshman_semester_levels = SemesterLevel.objects.filter(
                    semester=current_sem,
                    level__name__icontains='freshman',
                    is_active=True
                )
                
                # For Freshman levels, only end if their custom end date has passed
                # or if they don't have a custom end date (fall back to semester end)
                today = timezone.localdate()
                for sl in freshman_semester_levels:
                    if sl.custom_end_date:
                        if sl.custom_end_date <= today:
                            # Freshman semester should end too
                            sl.is_active = False
                            sl.save()
                        else:
                            # Freshman semester continues even though main semester ended
                            messages.info(request, f"Freshman level continues until {sl.custom_end_date} (custom schedule)")
                    else:
                        # No custom end date, end with main semester
                        sl.is_active = False
                        sl.save()
            else:
                # Fallback if no current semester found
                Semester.objects.filter(is_current=True).update(is_current=False, end_date=timezone.localdate())
            
            # Automatically promote students and graduate seniors
            promo_count, grad_count = perform_promotion()
            
            messages.warning(request, f"Academic Year marked as ENDED. Holiday announced and current semester closed. {promo_count} students promoted to next level, {grad_count} students graduated and deactivated.")
            
        elif action == 'reopen_year':
            config.academic_year_status = 'OPEN'
            config.is_holiday = False
            config.save()
            messages.success(request, "Academic Year has been REOPENED.")
            
        elif action == 'toggle_holiday':
            config.is_holiday = not config.is_holiday
            config.save()
            status = "announced" if config.is_holiday else "ended"
            messages.info(request, f"Holiday has been {status}.")
            
        # Semester Level Management Actions
        elif action == 'add_level_to_semester':
            semester_id = request.POST.get('semester_id')
            level_id = request.POST.get('level_id')
            custom_start = request.POST.get('custom_start_date')
            custom_end = request.POST.get('custom_end_date')
            
            semester = get_object_or_404(Semester, id=semester_id)
            level = get_object_or_404(Level, id=level_id)
            
            semester_level, created = SemesterLevel.objects.get_or_create(
                semester=semester,
                level=level,
                defaults={
                    'custom_start_date': custom_start if custom_start else None,
                    'custom_end_date': custom_end if custom_end else None,
                }
            )
            
            if created:
                if level.name.lower() == 'freshman':
                    messages.success(request, f"Freshman level added to {semester.name} with custom dates!")
                else:
                    messages.success(request, f"{level.name} level added to {semester.name}!")
            else:
                messages.info(request, f"{level.name} is already active in {semester.name}.")
                
        elif action == 'remove_level_from_semester':
            semester_id = request.POST.get('semester_id')
            level_id = request.POST.get('level_id')
            
            semester_level = SemesterLevel.objects.filter(
                semester_id=semester_id, 
                level_id=level_id
            ).first()
            
            if semester_level:
                level_name = semester_level.level.name
                semester_level.delete()
                messages.warning(request, f"{level_name} removed from semester.")
            else:
                messages.error(request, "Semester level not found.")
                
        elif action == 'update_freshman_dates':
            semester_level_id = request.POST.get('semester_level_id')
            custom_start = request.POST.get('custom_start_date')
            custom_end = request.POST.get('custom_end_date')
            
            semester_level = get_object_or_404(SemesterLevel, id=semester_level_id)
            if semester_level.level.name.lower() != 'freshman':
                messages.error(request, "Custom dates can only be set for Freshman level.")
            else:
                semester_level.custom_start_date = custom_start if custom_start else None
                semester_level.custom_end_date = custom_end if custom_end else None
                semester_level.save()
                messages.success(request, "Freshman semester dates updated!")
            
    all_levels = Level.objects.all().order_by('order')
    semester_levels = SemesterLevel.objects.select_related('semester', 'level').all()
    
    return render(request, 'demo/academic_config.html', {
        'sys_config': config,
        'semesters': semesters,
        'current_sem': current_sem,
        'is_almost_ended': is_almost_ended,
        'all_levels': all_levels,
        'semester_levels': semester_levels
    })

@login_required
@dean_required
def shift_management(request):
    """Dedicated page for managing shift requests"""
    config = SystemConfiguration.objects.first()
    semesters = Semester.objects.all().order_by('-start_date', '-created_at')
    current_sem = semesters.filter(is_current=True).first()
    
    # Calculate is_almost_ended for current semester
    is_almost_ended = False
    if current_sem and current_sem.end_date:
        days_until_end = (current_sem.end_date - timezone.now().date()).days
        is_almost_ended = days_until_end <= 7 and days_until_end >= 0
    
    # Handle POST actions
    if request.method == 'POST':
        action = request.POST.get('action')
        
        if action == 'save_shift_settings':
            config.enable_shift_selection = 'enable_shift_selection' in request.POST
            config.require_shift_reason = 'require_shift_reason' in request.POST
            config.require_work_document = 'require_work_document' in request.POST
            config.auto_approve_shifts = 'auto_approve_shifts' in request.POST
            
            # Handle shift limits
            morning_limit = request.POST.get('morning_shift_limit')
            afternoon_limit = request.POST.get('afternoon_shift_limit')
            
            config.morning_shift_limit = int(morning_limit) if morning_limit and morning_limit.strip() else None
            config.afternoon_shift_limit = int(afternoon_limit) if afternoon_limit and afternoon_limit.strip() else None
            
            config.save()
            messages.success(request, "Shift selection settings updated successfully!")
            
            # If shift selection is being enabled, create shift requests for all Fresh students
            if config.enable_shift_selection:
                fresh_level = Level.objects.filter(name='Freshman').first()
                if fresh_level:
                    fresh_students = StudentProfile.objects.filter(
                        classroom__level=fresh_level,
                        user__role='STUDENT'
                    ).select_related('user', 'classroom')
                    
                    created_count = 0
                    for student in fresh_students:
                        # Check if student already has a shift request
                        existing_request = ShiftRequest.objects.filter(
                            student=student,
                            status__in=['PENDING', 'APPROVED']
                        ).first()
                        
                        if not existing_request:
                            # Randomly assign shift (Morning or Afternoon)
                            import random
                            requested_shift = random.choice(['MORNING', 'AFTERNOON'])
                            
                            # Create shift request
                            ShiftRequest.objects.create(
                                student=student,
                                requested_shift=requested_shift,
                                reason='WORK',  # Default reason for testing
                                reason_detail=f'Automated shift request for {student.user.get_full_name()}',
                                status='PENDING'
                            )
                            created_count += 1
                    
                    if created_count > 0:
                        messages.info(request, f"Created {created_count} shift requests for Fresh students")
                    else:
                        messages.info(request, "All Fresh students already have shift requests")
            
        elif action == 'approve_shift_request':
            request_id = request.POST.get('request_id')
            try:
                shift_request = ShiftRequest.objects.get(id=request_id)
                if shift_request.can_approve():
                    shift_request.status = 'APPROVED'
                    shift_request.approved_by = request.user
                    shift_request.approved_at = timezone.now()
                    shift_request.save()
                    
                    # Update student's classroom shift if needed
                    if shift_request.student.classroom.shift != shift_request.requested_shift:
                        target_classroom = Classroom.objects.filter(
                            shift=shift_request.requested_shift,
                            level=shift_request.student.classroom.level
                        ).first()
                        
                        if target_classroom:
                            shift_request.student.classroom = target_classroom
                            shift_request.student.save()
                    
                    messages.success(request, f"Shift request approved for {shift_request.student.user.get_full_name()}")
                else:
                    messages.error(request, "Cannot approve this request due to capacity limits.")
            except ShiftRequest.DoesNotExist:
                messages.error(request, "Shift request not found.")
                
        elif action == 'reject_shift_request':
            request_id = request.POST.get('request_id')
            rejection_reason = request.POST.get('rejection_reason', '')
            try:
                shift_request = ShiftRequest.objects.get(id=request_id)
                shift_request.status = 'REJECTED'
                shift_request.rejection_reason = rejection_reason
                shift_request.approved_by = request.user
                shift_request.approved_at = timezone.now()
                shift_request.save()
                messages.success(request, f"Shift request rejected for {shift_request.student.user.get_full_name()}")
            except ShiftRequest.DoesNotExist:
                messages.error(request, "Shift request not found.")
                
        elif action == 'bulk_approve_shifts':
            request_ids = request.POST.getlist('request_ids')
            approved_count = 0
            for request_id in request_ids:
                try:
                    shift_request = ShiftRequest.objects.get(id=request_id)
                    if shift_request.can_approve():
                        shift_request.status = 'APPROVED'
                        shift_request.approved_by = request.user
                        shift_request.approved_at = timezone.now()
                        shift_request.save()
                        
                        # Update student's classroom shift if needed
                        if shift_request.student.classroom.shift != shift_request.requested_shift:
                            target_classroom = Classroom.objects.filter(
                                shift=shift_request.requested_shift,
                                level=shift_request.student.classroom.level
                            ).first()
                            
                            if target_classroom:
                                shift_request.student.classroom = target_classroom
                                shift_request.student.save()
                        
                        approved_count += 1
                except ShiftRequest.DoesNotExist:
                    continue
            
            messages.success(request, f"Bulk approved {approved_count} shift requests!")
            
        elif action == 'bulk_reject_shifts':
            request_ids = request.POST.getlist('request_ids')
            rejection_reason = request.POST.get('rejection_reason', '')
            rejected_count = 0
            for request_id in request_ids:
                try:
                    shift_request = ShiftRequest.objects.get(id=request_id)
                    shift_request.status = 'REJECTED'
                    shift_request.rejection_reason = rejection_reason
                    shift_request.approved_by = request.user
                    shift_request.approved_at = timezone.now()
                    shift_request.save()
                    rejected_count += 1
                except ShiftRequest.DoesNotExist:
                    continue
            
            messages.success(request, f"Bulk rejected {rejected_count} shift requests!")

    # Get data for template
    all_levels = Level.objects.all().order_by('order')
    semester_levels = SemesterLevel.objects.select_related('semester', 'level').all()
    shift_requests = ShiftRequest.objects.select_related('student__user', 'approved_by').all()
    
    # Calculate shift counts for template
    morning_approved_count = shift_requests.filter(requested_shift='MORNING', status='APPROVED').count()
    afternoon_approved_count = shift_requests.filter(requested_shift='AFTERNOON', status='APPROVED').count()
    
    return render(request, 'demo/shift_management.html', {
        'sys_config': config,
        'semesters': semesters,
        'current_sem': current_sem,
        'is_almost_ended': is_almost_ended,
        'all_levels': all_levels,
        'semester_levels': semester_levels,
        'shift_requests': shift_requests,
        'morning_approved_count': morning_approved_count,
        'afternoon_approved_count': afternoon_approved_count
    })

@login_required
@dean_required
def manage_courses(request):
    if not has_assistant_permission(request.user, 'can_manage_courses'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dean_dashboard')
        
    current_sem = Semester.objects.filter(is_current=True).first()
    semesters = Semester.objects.all().order_by('-created_at')
    selected_sem_id = request.GET.get('semester_id')
    selected_sem = current_sem
    if selected_sem_id:
        selected_sem = semesters.filter(id=selected_sem_id).first() or current_sem
    
    if request.method == 'POST':
        if not current_sem:
            messages.error(request, "No current semester set. Please configure a semester first.")
            return redirect('manage_courses')
            
        action = request.POST.get('action')
        if action == 'add_course':
            name = request.POST.get('name')
            code = request.POST.get('code')
            dept_id = request.POST.get('department')
            level_id = request.POST.get('level')
            
            try:
                Course.objects.create(
                    name=name,
                    code=code,
                    department_id=dept_id,
                    level_id=level_id,
                    semester=current_sem
                )
                messages.success(request, f"Course '{name}' added successfully to {current_sem.name}.")
            except IntegrityError:
                messages.error(request, f"Course code '{code}' already exists in this semester.")
        elif action == 'delete_course':
            course_id = request.POST.get('course_id')
            Course.objects.filter(id=course_id).delete()
            messages.success(request, "Course deleted successfully.")
        elif action == 'update_course':
            course_id = request.POST.get('course_id')
            name = request.POST.get('name')
            code = request.POST.get('code')
            dept_id = request.POST.get('department')
            level_id = request.POST.get('level')
            
            try:
                Course.objects.filter(id=course_id).update(
                    name=name,
                    code=code,
                    department_id=dept_id,
                    level_id=level_id
                )
                messages.success(request, f"Course '{name}' updated successfully.")
            except IntegrityError:
                messages.error(request, f"Course code '{code}' already exists in this semester.")
        elif action == 'clear_courses':
            Course.objects.filter(semester=current_sem).delete()
            messages.warning(request, f"All courses for {current_sem.name} have been removed.")
            
        return redirect('manage_courses')

    courses = Course.objects.filter(semester=selected_sem).select_related('level', 'department').order_by('level', 'name') if selected_sem else []
    departments = Department.objects.all()
    levels = Level.objects.all()
    
    return render(request, 'demo/manage_courses.html', {
        'courses': courses,
        'departments': departments,
        'levels': levels,
        'current_sem': current_sem,
        'selected_sem': selected_sem,
        'semesters': semesters
    })

@login_required
@dean_required
def manage_sessions(request):
    if not has_assistant_permission(request.user, 'can_manage_timetable'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dean_dashboard')
        
    config = SystemConfiguration.objects.first()
    if not config:
        config = SystemConfiguration.objects.create()

    def _ensure_time(value, fallback_str):
        """Accept time object or HH:MM/HH:MM:SS string and return datetime.time."""
        from datetime import time as time_mod
        if isinstance(value, time_mod):
            return value
        if isinstance(value, str):
            for fmt in ('%H:%M:%S', '%H:%M'):
                try:
                    return datetime.strptime(value, fmt).time()
                except ValueError:
                    continue
        return datetime.strptime(fallback_str, '%H:%M:%S').time()

    if request.method == 'POST':
        action = request.POST.get('action')
        
        if action == 'configure_sessions':
            work_days = request.POST.getlist('work_days')
            config.work_days = ','.join(work_days)
            config.morning_session_slots = int(request.POST.get('morning_session_slots', 6))
            config.morning_session_start_time = _ensure_time(
                request.POST.get('morning_session_start_time', '08:30:00'),
                '08:30:00'
            )
            config.morning_break_after_slot = int(request.POST.get('morning_break_after_slot', 3))
            config.morning_break_duration = int(request.POST.get('morning_break_duration', 15))
            config.morning_policy = request.POST.get('morning_policy', 'TWO_COURSES')
            
            m_durs = []
            for i in range(1, config.morning_session_slots + 1):
                m_durs.append(request.POST.get(f'morning_duration_{i}', '60'))
            config.morning_session_durations = ",".join(m_durs)

            config.afternoon_session_slots = int(request.POST.get('afternoon_session_slots', 4))
            config.afternoon_session_start_time = _ensure_time(
                request.POST.get('afternoon_session_start_time', '14:00:00'),
                '14:00:00'
            )
            config.afternoon_break_after_slot = int(request.POST.get('afternoon_break_after_slot', 2))
            config.afternoon_break_duration = int(request.POST.get('afternoon_break_duration', 15))
            config.afternoon_policy = request.POST.get('afternoon_policy', 'TWO_COURSES')
            
            a_durs = []
            for i in range(1, config.afternoon_session_slots + 1):
                a_durs.append(request.POST.get(f'afternoon_duration_{i}', '60'))
            config.afternoon_session_durations = ",".join(a_durs)

            config.fresh_session_slots = int(request.POST.get('fresh_session_slots', 4))
            config.fresh_session_start_time = _ensure_time(
                request.POST.get('fresh_session_start_time', '18:30:00'),
                '18:30:00'
            )
            config.fresh_break_after_slot = int(request.POST.get('fresh_break_after_slot', 2))
            config.fresh_break_duration = int(request.POST.get('fresh_break_duration', 15))
            config.fresh_policy = request.POST.get('fresh_policy', 'TWO_COURSES')
            
            f_durs = []
            for i in range(1, config.fresh_session_slots + 1):
                f_durs.append(request.POST.get(f'fresh_duration_{i}', '60'))
            config.fresh_session_durations = ",".join(f_durs)
            
            config.save()
            
            # Recalibrate all existing daily sessions to the new config
            dummy_date = datetime.today()
            sessions_to_update = DailySession.objects.select_related('classroom').all()
            for session in sessions_to_update:
                if session.classroom.shift == 'AFTERNOON':
                    start_val = config.afternoon_session_start_time
                    break_after = config.afternoon_break_after_slot
                    break_dur = config.afternoon_break_duration
                    durations = [int(d) for d in config.afternoon_session_durations.split(',')] if config.afternoon_session_durations else []
                elif session.classroom.shift == 'FRESH':
                    start_val = config.fresh_session_start_time
                    break_after = config.fresh_break_after_slot
                    break_dur = config.fresh_break_duration
                    durations = [int(d) for d in config.fresh_session_durations.split(',')] if config.fresh_session_durations else []
                else:
                    start_val = config.morning_session_start_time
                    break_after = config.morning_break_after_slot
                    break_dur = config.morning_break_duration
                    durations = [int(d) for d in config.morning_session_durations.split(',')] if config.morning_session_durations else []
                
                start_dt = datetime.combine(dummy_date, _ensure_time(start_val, '08:30:00'))
                offset = sum(durations[:session.session_number-1])
                if session.session_number > break_after:
                    offset += break_dur
                    
                s_start = start_dt + timedelta(minutes=offset)
                this_dur = durations[session.session_number-1] if len(durations) >= session.session_number else 60
                s_end = s_start + timedelta(minutes=this_dur)
                
                session.start_time = s_start.time()
                session.end_time = s_end.time()
                
            DailySession.objects.bulk_update(sessions_to_update, ['start_time', 'end_time'])
            messages.success(request, "Timetable configuration updated.")
            return redirect('manage_sessions')
            
        elif action == 'add_session':
            day = request.POST.get('day_of_week')
            session_number = int(request.POST.get('session_number'))
            course_id = request.POST.get('course')
            teacher_id = request.POST.get('teacher')
            classroom_id = request.POST.get('classroom')
            
            # Get classroom shift to determine config
            classroom = Classroom.objects.get(id=classroom_id)
            if classroom.shift == 'AFTERNOON':
                shift_start_time = config.afternoon_session_start_time
                break_after = config.afternoon_break_after_slot
                break_dur = config.afternoon_break_duration
                durations_raw = config.afternoon_session_durations.split(',')
                policy = config.afternoon_policy
                active_slots = config.afternoon_session_slots
            elif classroom.shift == 'FRESH':
                shift_start_time = config.fresh_session_start_time
                break_after = config.fresh_break_after_slot
                break_dur = config.fresh_break_duration
                durations_raw = config.fresh_session_durations.split(',')
                policy = config.fresh_policy
                active_slots = config.fresh_session_slots
            else:
                shift_start_time = config.morning_session_start_time
                break_after = config.morning_break_after_slot
                break_dur = config.morning_break_duration
                durations_raw = config.morning_session_durations.split(',')
                policy = config.morning_policy
                active_slots = config.morning_session_slots
            
            durations = [int(d) for d in durations_raw]
            
            # Calculate time based on session_number
            dummy_date = datetime.today()
            start_datetime = datetime.combine(dummy_date, _ensure_time(shift_start_time, '08:30:00'))
            
            # Base offset from previous durations
            offset_minutes = sum(durations[:session_number-1])
            # Add break duration if session is after break
            if session_number > break_after:
                offset_minutes += break_dur
                
            slot_start = start_datetime + timedelta(minutes=offset_minutes)
            this_duration = durations[session_number-1] if len(durations) >= session_number else 60
            slot_end = slot_start + timedelta(minutes=this_duration)
            
            start = slot_start.time()
            end = slot_end.time()
            
            # Conflict checking moved to loop below
            pass # placeholder
            
            # Removed old conflict check
            pass
                
            # Policy-based slot targeting
            target_slots = []
            if policy == 'ONE_COURSE':
                target_slots = list(range(1, active_slots + 1))
            elif policy == 'TWO_COURSES':
                if session_number <= break_after:
                    target_slots = list(range(1, break_after + 1))
                else:
                    target_slots = list(range(break_after + 1, active_slots + 1))
            else:
                target_slots = [session_number]

            for slot_num in target_slots:
                # Calculate times for each slot
                offset = sum(durations[:slot_num-1])
                if slot_num > break_after:
                    offset += break_dur
                
                s_start = start_datetime + timedelta(minutes=offset)
                this_dur = durations[slot_num-1] if len(durations) >= slot_num else 60
                s_end = s_start + timedelta(minutes=this_dur)
                
                # Teacher conflict check: Teacher is booked elsewhere in the SAME shift and slot
                # Different shifts (Morning/Afternoon/Fresh) run at different times, so they never conflict
                teacher_conflict = DailySession.objects.filter(
                    teacher_id=teacher_id,
                    day_of_week=day,
                    session_number=slot_num,
                    classroom__shift=classroom.shift  # Only conflict within the same shift
                ).exclude(classroom_id=classroom_id).select_related('classroom__level').first()
                
                if teacher_conflict:
                    cls_obj = teacher_conflict.classroom
                    error_msg = f"Teacher is already assigned to {cls_obj.level.name} - {cls_obj.name} ({cls_obj.get_shift_display()} Shift) on {day} Session {slot_num}."
                    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                        return JsonResponse({'status': 'error', 'message': error_msg}, status=400)
                    messages.error(request, error_msg)
                    return redirect(reverse('manage_sessions') + f'?classroom_id={classroom_id}')

                # Update or create the session
                DailySession.objects.update_or_create(
                    classroom_id=classroom_id,
                    day_of_week=day,
                    session_number=slot_num,
                    defaults={
                        'start_time': s_start.time(),
                        'end_time': s_end.time(),
                        'course_id': course_id,
                        'teacher_id': teacher_id
                    }
                )
            
            messages.success(request, f"Schedule updated successfully (Policy: {policy}).")
            return redirect(reverse('manage_sessions') + f'?classroom_id={classroom_id}')
        elif action == 'delete_session':
            session_id = request.POST.get('session_id')
            session = DailySession.objects.filter(id=session_id).first()
            if session:
                cls_id = session.classroom_id
                session.delete()
                messages.success(request, "Session removed from timetable.")
                return redirect(reverse('manage_sessions') + f'?classroom_id={cls_id}')
            
        return redirect('manage_sessions')

    # Base filter references
    from .models import Department
    departments = Department.objects.all().order_by('name')
    levels = Level.objects.all().order_by('name')
    shifts = Classroom.SHIFT_CHOICES
    
# GET parameters
    department_id = request.GET.get('department_id') or ''
    level_id = request.GET.get('level_id') or ''
    shift = request.GET.get('shift') or ''
    classroom_id = request.GET.get('classroom_id') or ''
    
    # Filter Classrooms
    classrooms_qs = Classroom.objects.select_related('level').all().order_by('level', 'name')
    if level_id:
        classrooms_qs = classrooms_qs.filter(level_id=level_id)
    if shift:
        classrooms_qs = classrooms_qs.filter(shift=shift)
    classrooms = classrooms_qs
    
    # Determine Selected Classroom
    selected_classroom = None
    if classroom_id:
        try:
            selected_classroom = Classroom.objects.get(id=classroom_id)
        except Classroom.DoesNotExist:
            pass
            
    # Filter Courses based on selections (and semester)
    current_sem = Semester.objects.filter(is_current=True).first()
    courses_qs = Course.objects.filter(semester=current_sem) if current_sem else Course.objects.all()
    if department_id:
        courses_qs = courses_qs.filter(department_id=department_id)
    if level_id:
        courses_qs = courses_qs.filter(level_id=level_id)
    if selected_classroom:
        courses_qs = courses_qs.filter(level=selected_classroom.level)
    courses = courses_qs.order_by('name')

    teachers = User.objects.filter(role='TEACHER').order_by('first_name')
    
    # Grid Data Preparation
    work_days_list = config.get_work_days_list()
    work_days_names = [(day, dict(DailySession.DAY_CHOICES).get(day, day)) for day in work_days_list]
    
    # Determine slots based on selected classroom or default
    if selected_classroom:
        if selected_classroom.shift == 'AFTERNOON':
            active_slots = config.afternoon_session_slots
        elif selected_classroom.shift == 'FRESH':
            active_slots = config.fresh_session_slots
        else:
            active_slots = config.morning_session_slots
    else:
        active_slots = config.morning_session_slots
        
    session_slots_range = list(range(1, active_slots + 1))
    
    # Generate structured timetable ONLY for the selected classroom (if any)
    structured_timetable = None
    if selected_classroom:
        # Get all sessions for this classroom
        sessions = DailySession.objects.filter(classroom=selected_classroom).select_related('course', 'teacher', 'classroom').order_by('day_of_week', 'session_number')
        
        grid = []
        # Get config for shift
        if selected_classroom.shift == 'AFTERNOON':
            break_after = config.afternoon_break_after_slot
            break_dur = config.afternoon_break_duration
            shift_start = config.afternoon_session_start_time
            durations_raw = config.afternoon_session_durations.split(',')
            policy = config.afternoon_policy
        elif selected_classroom.shift == 'FRESH':
            break_after = config.fresh_break_after_slot
            break_dur = config.fresh_break_duration
            shift_start = config.fresh_session_start_time
            durations_raw = config.fresh_session_durations.split(',')
            policy = config.fresh_policy
        else:
            break_after = config.morning_break_after_slot
            break_dur = config.morning_break_duration
            shift_start = config.morning_session_start_time
            durations_raw = config.morning_session_durations.split(',')
            policy = config.morning_policy
            
        durations = [int(d) for d in durations_raw]

        # 1. Build Column Headers (Sessions + Breaks)
        header_slots = []
        dummy_date = datetime.today()
        base_datetime = datetime.combine(dummy_date, _ensure_time(shift_start, '08:30:00'))
        
        current_offset = 0
        for slot in range(1, active_slots + 1):
            # Session slot
            interval = durations[slot-1] if len(durations) >= slot else 60
            s_start = base_datetime + timedelta(minutes=current_offset)
            s_end = s_start + timedelta(minutes=interval)
            
            header_slots.append({
                'type': 'session',
                'number': slot,
                'start_time': s_start.time(),
                'end_time': s_end.time()
            })
            current_offset += interval
            
            # Inject break after this slot if configured
            if slot == break_after and break_dur > 0:
                b_start = base_datetime + timedelta(minutes=current_offset)
                b_end = b_start + timedelta(minutes=break_dur)
                header_slots.append({
                    'type': 'break',
                    'start_time': b_start.time(),
                    'end_time': b_end.time(),
                    'duration': break_dur
                })
                current_offset += break_dur

        # 2. Build Day Rows
        grid_rows = []
        for day_code, day_name in work_days_names:
            row_cells = []
            for slot_info in header_slots:
                if slot_info['type'] == 'session':
                    # Find matching session in DB
                    cell_session = next((s for s in sessions if s.day_of_week == day_code and s.session_number == slot_info['number']), None)
                    row_cells.append({
                        'type': 'session',
                        'data': cell_session,
                        'slot_info': slot_info,
                        'day_code': day_code
                    })
                else:
                    row_cells.append({'type': 'break'})
            
            grid_rows.append({
                'day_name': day_name,
                'day_code': day_code,
                'cells': row_cells
            })
            
        structured_timetable = {
            'classroom': selected_classroom,
            'header_slots': header_slots,
            'rows': grid_rows,
            'policy': policy,
            'break_after': break_after
        }
    
    return render(request, 'demo/manage_sessions.html', {
        'departments': departments,
        'levels': levels,
        'shifts': shifts,
        'classrooms': classrooms,
        'courses': courses,
        'teachers': teachers,
        'days': DailySession.DAY_CHOICES,
        'config': config,
        'work_days_names': work_days_names,
        'session_slots_range': session_slots_range,
        'structured_timetable': structured_timetable,
        
        # passed back for maintaining selected state in UI UI
        'selected_department_id': int(department_id) if department_id.isdigit() else '',
        'selected_level_id': int(level_id) if level_id.isdigit() else '',
        'selected_shift': shift,
        'selected_classroom_id': int(classroom_id) if classroom_id.isdigit() else '',
    })

import json
@login_required
@dean_required
def dean_exam_config(request):
    if not has_assistant_permission(request.user, 'can_manage_exams'):
        return JsonResponse({'success': False, 'message': 'Access denied. Specific permission required.'})
    
    current_sem = Semester.objects.filter(is_current=True).first()
    
    if request.method == 'POST':
        if not current_sem:
            return JsonResponse({'success': False, 'message': 'No active semester found.'})
            
        try:
            data = json.loads(request.body)
            exam_type = data.get('exam_type')
            start_date = data.get('start_date')
            end_date = data.get('end_date')
            exams_data = data.get('exams', [])
            
            # Update the Semester's global exam window based on wizard input
            if exam_type == 'MID':
                current_sem.mid_exam_start = start_date
                current_sem.mid_exam_end = end_date
            else:
                current_sem.final_exam_start = start_date
                current_sem.final_exam_end = end_date
            current_sem.save()
            
            from django.db import transaction
            
            with transaction.atomic():
                # We optionally could delete existing exams for this department/level/type
                # But for now, just append them.
                
                created_count = 0
                for ex in exams_data:
                    # Find a valid classroom for this level explicitly to prevent the Dean from having to manually assign it
                    classroom = Classroom.objects.filter(level_id=ex.get('level_id')).first()
                    # Fallback to any classroom if the level doesn't have one explicitly mapped
                    if not classroom:
                        classroom = Classroom.objects.first()
                        
                    ExamSession.objects.create(
                        date=ex['date'],
                        start_time=ex['start_time'],
                        end_time=ex['end_time'],
                        course_id=ex['course_id'],
                        classroom_id=classroom.id if classroom else None,
                        semester=current_sem,
                        exam_type=exam_type
                    )
                    created_count += 1
                    
            return JsonResponse({'success': True, 'message': f'Successfully scheduled {created_count} exams.'})
            
        except Exception as e:
            return JsonResponse({'success': False, 'message': str(e)})

    # GET Request: Prepare data for the JS Wizard
    departments = Department.objects.all()
    if current_sem:
        # Only show levels that are active in the current semester
        active_semester_levels = SemesterLevel.objects.filter(semester=current_sem, is_active=True).select_related('level')
        all_levels = Level.objects.filter(id__in=active_semester_levels.values_list('level_id', flat=True)).order_by('order')
        filter_level_id = request.GET.get('filter_level')
        if filter_level_id:
            levels = all_levels.filter(id=filter_level_id)
            exams = exams.filter(course__level_id=filter_level_id)
        else:
            levels = all_levels
    else:
        all_levels = Level.objects.none()
        levels = Level.objects.none()
    
    # Needs to be serialized for Alpine/Vanilla JS
    courses_qs = Course.objects.all()
    courses_data = list(courses_qs.values('id', 'name', 'code', 'department_id', 'level_id'))
    
    classrooms_qs = Classroom.objects.select_related('level').all()
    classrooms_data = list(classrooms_qs.values('id', 'name', 'level_id', 'shift'))

    return render(request, 'demo/exam_config.html', {
        'current_sem': current_sem,
        'departments': departments,
        'levels': levels,
        'courses': courses_data,
        'classrooms': classrooms_data,
        'exam_types': ExamSession.EXAM_TYPE_CHOICES
    })

@login_required
@dean_required
def manage_exams(request):
    if not has_assistant_permission(request.user, 'can_manage_exams'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dean_dashboard')
        
    current_sem = Semester.objects.filter(is_current=True).first()
    
    if request.method == 'POST':
        if not current_sem:
            messages.error(request, "No current semester set. Please configure a semester first.")
            return redirect('manage_exams')
            
        action = request.POST.get('action')
        if action in ['add_exam', 'edit_exam']:
            date = request.POST.get('date')
            start = request.POST.get('start_time')
            end = request.POST.get('end_time')
            course_id = request.POST.get('course')
            classroom_id = request.POST.get('classroom')
            exam_type = request.POST.get('exam_type')
            exam_id = request.POST.get('exam_id')
            
            # Conflict check: Classroom, Date, and overlapping time (excluding current exam if editing)
            conflict_qs = ExamSession.objects.filter(
                classroom_id=classroom_id,
                date=date,
                start_time__lt=end,
                end_time__gt=start,
                semester=current_sem
            )
            if action == 'edit_exam' and exam_id:
                conflict_qs = conflict_qs.exclude(id=exam_id)
                
            if conflict_qs.exists():
                messages.error(request, "This classroom is already booked for another exam at this time.")
                return redirect('manage_exams')

            if action == 'edit_exam' and exam_id:
                ExamSession.objects.filter(id=exam_id).update(
                    date=date,
                    start_time=start,
                    end_time=end,
                    course_id=course_id,
                    classroom_id=classroom_id,
                    exam_type=exam_type
                )
                messages.success(request, "Exam session updated successfully.")
            else:
                ExamSession.objects.create(
                    date=date,
                    start_time=start,
                    end_time=end,
                    course_id=course_id,
                    classroom_id=classroom_id,
                    semester=current_sem,
                    exam_type=exam_type
                )
                messages.success(request, f"{exam_type} exam scheduled successfully.")
        elif action == 'delete_exam':
            exam_id = request.POST.get('exam_id')
            ExamSession.objects.filter(id=exam_id).delete()
            messages.success(request, "Exam session removed.")
        elif action == 'clear_mid_exams':
            ExamSession.objects.filter(semester=current_sem, exam_type='MID').delete()
            messages.success(request, "All midterm exams cleared.")
        elif action == 'clear_final_exams':
            ExamSession.objects.filter(semester=current_sem, exam_type='FINAL').delete()
            messages.success(request, "All final exams cleared.")
            
        return redirect('manage_exams')

    exams = ExamSession.objects.filter(semester=current_sem).select_related('course', 'classroom').order_by('date', 'start_time') if current_sem else []
    
    # Check if we should show previous exams
    show_previous_exams = request.GET.get('show_previous_exams') == 'true'
    
    if current_sem:
        # Only show levels that are active in the current semester
        active_semester_levels = SemesterLevel.objects.filter(semester=current_sem, is_active=True).select_related('level')
        all_levels = Level.objects.filter(id__in=active_semester_levels.values_list('level_id', flat=True)).order_by('order')
        filter_level_id = request.GET.get('filter_level')
        
        # Filter by level if specified
        if filter_level_id:
            levels = all_levels.filter(id=filter_level_id)
            exams = exams.filter(course__level_id=filter_level_id)
        else:
            levels = all_levels
            
        # Hide previous exams unless explicitly requested
        if not show_previous_exams:
            today = timezone.now().date()
            # Show exams from today onwards (current week and future)
            exams = exams.filter(date__gte=today)
            
    else:
        all_levels = Level.objects.none()
        levels = Level.objects.none()
    
    # Restructure exams: Rows = Dates, Columns = Levels
    exams_by_date = {}
    for exam in exams:
        if exam.date not in exams_by_date:
            exams_by_date[exam.date] = {l.id: [] for l in levels}
        exams_by_date[exam.date][exam.course.level_id].append(exam)
        
    schedule_rows = []
    # exams_by_date keys (dates) are naturally ordered if we iterate carefully
    sorted_dates = sorted(exams_by_date.keys())
    for d in sorted_dates:
        level_exams = []
        for l in levels:
            level_exams.append(exams_by_date[d][l.id])
            
        schedule_rows.append({
            'date': d,
            'level_exams': level_exams
        })

    courses = Course.objects.all()
    classrooms = Classroom.objects.select_related('level').all()
    
    return render(request, 'demo/manage_exams.html', {
        'exams': exams,
        'levels': levels,
        'all_levels': all_levels,
        'filter_level_id': filter_level_id,
        'schedule_rows': schedule_rows,
        'courses': courses,
        'classrooms': classrooms,
        'current_sem': current_sem,
        'exam_types': ExamSession.EXAM_TYPE_CHOICES,
        'show_previous_exams': show_previous_exams
    })


@login_required
@dean_required
def dean_attendance(request):
    if not has_assistant_permission(request.user, 'can_manage_attendance'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dean_dashboard')
        
    from datetime import datetime, timedelta
    from django.utils import timezone
    
    config = SystemConfiguration.objects.first()
    now = timezone.now()
    
    # Auto-relock any sessions that were unlocked more than 10 min ago
    expired_unlocks = AttendanceSession.objects.filter(
        is_locked=False,
        is_submitted=False,
        unlocked_at__isnull=False,
        unlocked_at__lt=now - timedelta(minutes=10)
    )
    expired_unlocks.update(is_locked=True, is_submitted=True)
    
    # Filters
    selected_shift = request.GET.get('shift', '')
    selected_level = request.GET.get('level', '')
    selected_classroom = request.GET.get('classroom', '')
    selected_session = request.GET.get('session', '')
    date_str = request.GET.get('date', timezone.localdate().strftime('%Y-%m-%d'))
    
    try:
        selected_date = datetime.strptime(date_str, '%Y-%m-%d').date()
    except (ValueError, TypeError):
        selected_date = timezone.localdate()
    
    # Get filter options
    shifts = Classroom.SHIFT_CHOICES
    levels = Level.objects.all()
    classrooms_qs = Classroom.objects.select_related('level').all()
    if selected_shift:
        classrooms_qs = classrooms_qs.filter(shift=selected_shift)
    if selected_level:
        classrooms_qs = classrooms_qs.filter(level_id=selected_level)
    
    # Get day code for the selected date
    day_map = {5: 'SAT', 6: 'SUN', 0: 'MON', 1: 'TUE', 2: 'WED', 3: 'THU', 4: 'FRI'}
    day_code = day_map.get(selected_date.weekday(), '')
    
    # Available sessions for the dropdown
    available_sessions = []
    if selected_classroom:
        available_sessions = DailySession.objects.filter(
            classroom_id=selected_classroom,
            day_of_week=day_code
        ).select_related('course').order_by('session_number')
    
    # Build attendance data
    attendance_data = []
    if selected_classroom:
        classroom = Classroom.objects.filter(id=selected_classroom).select_related('level').first()
        if classroom:
            sessions = DailySession.objects.filter(
                classroom=classroom,
                day_of_week=day_code
            ).select_related('course', 'teacher').order_by('session_number')
            
            # Filter by selected session
            if selected_session:
                sessions = sessions.filter(session_number=selected_session)
            
            students = StudentProfile.objects.filter(
                classroom=classroom
            ).select_related('user').order_by('user__first_name', 'user__last_name')
            
            for session in sessions:
                att_session = AttendanceSession.objects.filter(
                    daily_session=session,
                    date=selected_date
                ).first()
                
                # Calculate unlock remaining time
                unlock_remaining = None
                if att_session and att_session.unlocked_at and not att_session.is_locked:
                    elapsed = (now - att_session.unlocked_at).total_seconds()
                    remaining = max(0, 600 - elapsed)  # 600 seconds = 10 min
                    if remaining > 0:
                        unlock_remaining = int(remaining)
                
                student_records = []
                for student in students:
                    if att_session:
                        record = AttendanceRecord.objects.filter(
                            attendance_session=att_session,
                            student=student
                        ).first()
                        status = record.status if record else 'P'
                    else:
                        status = 'P'
                    
                    student_records.append({
                        'student': student,
                        'status': status,
                    })
                
                attendance_data.append({
                    'session': session,
                    'att_session': att_session,
                    'is_submitted': att_session.is_submitted if att_session else False,
                    'is_locked': att_session.is_locked if att_session else False,
                    'student_records': student_records,
                    'not_taken': att_session is None,
                    'unlock_remaining': unlock_remaining,
                })
    
    return render(request, 'demo/dean_attendance.html', {
        'shifts': shifts,
        'levels': levels,
        'classrooms': classrooms_qs,
        'available_sessions': available_sessions,
        'selected_shift': selected_shift,
        'selected_level': selected_level,
        'selected_classroom': selected_classroom,
        'selected_session': selected_session,
        'selected_date': selected_date,
        'date_str': date_str,
        'attendance_data': attendance_data,
        'day_code': day_code,
    })


@login_required
@dean_required
def dean_edit_attendance(request, session_id, date_str):
    if not has_assistant_permission(request.user, 'can_manage_attendance'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dean_dashboard')
        
    from datetime import datetime
    
    session = DailySession.objects.select_related('course', 'classroom', 'classroom__level', 'teacher').get(id=session_id)
    target_date = datetime.strptime(date_str, '%Y-%m-%d').date()
    
    att_session, created = AttendanceSession.objects.get_or_create(
        daily_session=session,
        date=target_date,
        defaults={'teacher': session.teacher}
    )
    
    students = StudentProfile.objects.filter(
        classroom=session.classroom
    ).select_related('user').order_by('user__first_name', 'user__last_name')
    
    if request.method == 'POST':
        for student in students:
            status = request.POST.get(f'student_{student.id}', 'P')
            AttendanceRecord.objects.update_or_create(
                attendance_session=att_session,
                student=student,
                defaults={'status': status}
            )
        
        if not att_session.is_submitted:
            from django.utils import timezone
            att_session.is_submitted = True
            att_session.submitted_at = timezone.now()
        att_session.is_locked = True
        att_session.save()
        
        messages.success(request, f"Attendance updated for {session.course.name} on {target_date}.")
        return redirect(f"{reverse('dean_attendance')}?classroom={session.classroom.id}&date={date_str}&shift={session.classroom.shift}")
    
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
    
    return render(request, 'demo/dean_edit_attendance.html', {
        'session': session,
        'target_date': target_date,
        'att_session': att_session,
        'student_records': student_records,
    })


@login_required
@dean_required
def dean_unlock_attendance(request, session_id, date_str):
    if not has_assistant_permission(request.user, 'can_unlock_attendance'):
        messages.error(request, "Access denied. 'Unlock Attendance' permission required.")
        return redirect('dean_attendance')
        
    from django.utils import timezone
    from datetime import datetime
    
    session = DailySession.objects.select_related('course', 'teacher').get(id=session_id)
    target_date = datetime.strptime(date_str, '%Y-%m-%d').date()
    
    att_session, created = AttendanceSession.objects.get_or_create(
        daily_session=session,
        date=target_date,
        defaults={'teacher': session.teacher}
    )
    
    att_session.is_locked = False
    att_session.is_submitted = False
    att_session.unlocked_at = timezone.now()
    att_session.save()
    
    # Check for any pending unlock requests and approve them
    pending_request = AttendanceUnlockRequest.objects.filter(
        daily_session=session,
        date=target_date,
        status='PENDING'
    ).first()
    
    if pending_request:
        pending_request.status = 'APPROVED'
        pending_request.save()
        messages.success(request, f"Request approved. Attendance unlocked for {session.course.name} on {date_str}.")
    else:
        messages.success(request, f"Attendance unlocked for {att_session.daily_session.course.name} on {att_session.date}. The teacher has 10 minutes to take attendance.")
    
    referer = request.META.get('HTTP_REFERER', '')
    if referer:
        return redirect(referer)
    return redirect('dean_attendance')


@login_required
@dean_required
def dean_permit_late(request, session_id, date_str):
    if not has_assistant_permission(request.user, 'can_manage_attendance'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dean_attendance')
        
    from datetime import datetime
    
    session = DailySession.objects.select_related('course', 'teacher').get(id=session_id)
    target_date = datetime.strptime(date_str, '%Y-%m-%d').date()
    
    att_session, created = AttendanceSession.objects.get_or_create(
        daily_session=session,
        date=target_date,
        defaults={'teacher': session.teacher}
    )
    
    att_session.allow_teacher_late = True
    att_session.save()
    
    messages.success(request, f"Late attendance permitted for teacher {session.teacher.get_full_name()} in {session.course.name} on {target_date}.")
    
    referer = request.META.get('HTTP_REFERER', '')
    if referer:
        return redirect(referer)
    return redirect('dean_attendance')


@login_required
@dean_required
def dean_deny_late(request, session_id, date_str):
    if not has_assistant_permission(request.user, 'can_manage_attendance'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dean_attendance')
        
    from datetime import datetime
    
    session = DailySession.objects.select_related('course', 'teacher').get(id=session_id)
    target_date = datetime.strptime(date_str, '%Y-%m-%d').date()
    
    att_session = AttendanceSession.objects.filter(
        daily_session=session,
        date=target_date,
    ).first()
    
    if att_session:
        att_session.allow_teacher_late = False
        att_session.save()
        messages.success(request, f"Late attendance capability revoked for teacher {session.teacher.get_full_name()} in {session.course.name} on {target_date}.")
    
    referer = request.META.get('HTTP_REFERER', '')
    if referer:
        return redirect(referer)
    return redirect('dean_attendance')


@login_required
@dean_required
def dean_lock_attendance(request, att_session_id):
    if not has_assistant_permission(request.user, 'can_manage_attendance'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dean_attendance')
        
    att_session = AttendanceSession.objects.get(id=att_session_id)
    att_session.is_locked = True
    att_session.is_submitted = True
    att_session.unlocked_at = None
    att_session.save()
    
    messages.success(request, f"Attendance locked for {att_session.daily_session.course.name} on {att_session.date}.")
    
    referer = request.META.get('HTTP_REFERER', '')
    if referer:
        return redirect(referer)
    return redirect('dean_attendance')

@login_required
@dean_required
def dean_missed_attendance(request):
    if not has_assistant_permission(request.user, 'can_manage_attendance'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dean_dashboard')
        
    from datetime import datetime, timedelta
    from django.utils import timezone
    
    date_str = request.GET.get('date')
    if date_str:
        try:
            base_date = datetime.strptime(date_str, '%Y-%m-%d').date()
        except ValueError:
            base_date = timezone.now().date()
    else:
        base_date = timezone.now().date()
        
    import pytz
    riyadh_tz = pytz.timezone('Asia/Riyadh')
    now = timezone.now()
    target_date = base_date
    missed_sessions = []
    
    # Robust day code calculation
    day_map = {5: 'SAT', 6: 'SUN', 0: 'MON', 1: 'TUE', 2: 'WED', 3: 'THU', 4: 'FRI'}
    day_code = day_map.get(target_date.weekday(), '')
    
    if day_code:
        # Get all planned sessions for this date
        expected_sessions = DailySession.objects.filter(
            day_of_week=day_code
        ).select_related('course', 'teacher', 'classroom').order_by('start_time')
        
        # Get actual submitted attendance for this date
        submitted_sessions = AttendanceSession.objects.filter(
            date=target_date,
            is_submitted=True
        ).values_list('daily_session_id', flat=True)
        
        for session in expected_sessions:
            if session.id in submitted_sessions:
                continue
                
            # Check if session completion time passed on that date
            session_dt_end = riyadh_tz.localize(datetime.combine(target_date, session.end_time))
            if now > session_dt_end:
                missed_sessions.append({
                    'session': session,
                    'date': target_date,
                    'date_str': target_date.strftime('%Y-%m-%d')
                })
            
    return render(request, 'demo/dean_missed_attendance.html', {
        'target_date': base_date,
        'missed_sessions': missed_sessions,
        'date_str': base_date.strftime('%Y-%m-%d')
    })


@login_required
@dean_required
def lookup_student(request):
    if not has_assistant_permission(request.user, 'can_manage_analytics'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dean_dashboard')
        
    """Allows the Dean to look up a student's comprehensive profile including attendance, academics, and usage."""
    student_id = request.GET.get('student_id', '').strip()
    student = None
    attendance_data = None
    academic_data = None
    usage_data = None
    overall_status = None
    is_globally_frozen = False
    active_global_freeze = None
    
    if student_id:
        student = StudentProfile.objects.filter(student_id=student_id).select_related('user', 'classroom', 'classroom__level', 'department').first()
        if student:
            attendance_data = student.get_attendance_stats()
            academic_data = student.get_academic_stats()
            usage_data = student.get_system_usage_stats()
            overall_status = student.get_overall_status()
            
            # Check for active global suspension
            active_global_freeze = GlobalAttendanceSuspension.objects.filter(end_date__isnull=True).first()
            is_globally_frozen = active_global_freeze is not None
            
            if not attendance_data:
                messages.warning(request, f"No active semester found. Cannot calculate full attendance for {student_id}.")
        else:
            messages.error(request, f"Student with ID '{student_id}' not found.")
            
    return render(request, 'demo/dean_lookup_student.html', {
        'student': student,
        'attendance_data': attendance_data,
        'academic_data': academic_data,
        'usage_data': usage_data,
        'overall_status': overall_status,
        'student_id': student_id,
        'is_globally_frozen': is_globally_frozen,
        'active_global_freeze': active_global_freeze
    })

@login_required
@dean_required
def dean_toggle_global_freeze(request):
    if not has_assistant_permission(request.user, 'can_manage_analytics'):
        messages.error(request, "Access denied.")
        return redirect('dean_dashboard')
        
    active_freeze = GlobalAttendanceSuspension.objects.filter(end_date__isnull=True).first()
    
    if active_freeze:
        # End it yesterday so today starts counting again
        yesterday = timezone.localdate() - timedelta(days=1)
        if active_freeze.start_date >= timezone.localdate():
            active_freeze.delete()
        else:
            active_freeze.end_date = yesterday
            active_freeze.save()
        messages.success(request, "System-wide attendance tracking reactivated.")
    else:
        GlobalAttendanceSuspension.objects.create(
            start_date=timezone.localdate()
        )
        messages.success(request, "System-wide attendance tracking frozen (stuck) for all students.")
        
    return redirect('dean_dashboard')

@login_required
@dean_required
def dean_assessment_list(request):
    if not has_assistant_permission(request.user, 'can_manage_assessments'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dean_dashboard')
        
    """Global view for the Dean to see all quizzes, assignments, and exams with dependent filters."""
    from .models import AssessmentSegment, Level, Course, Classroom
    
    shift = request.GET.get('shift')
    level_id = request.GET.get('level')
    course_id = request.GET.get('course')
    assessment_type = request.GET.get('type')
    
    assessments = AssessmentSegment.objects.select_related('course', 'classroom', 'teacher', 'course__level').all().order_by('-created_at')
    
    if shift:
        assessments = assessments.filter(classroom__shift=shift)
    if level_id:
        assessments = assessments.filter(course__level_id=level_id)
    if course_id:
        assessments = assessments.filter(course_id=course_id)
    if assessment_type:
        assessments = assessments.filter(type=assessment_type)
        
    # Dependent Dropdowns Logic
    levels = Level.objects.all()
    if shift:
        levels = levels.filter(classrooms__shift=shift).distinct()
        
    courses = Course.objects.all()
    if level_id:
        courses = courses.filter(level_id=level_id)
    elif shift:
        courses = courses.filter(level__in=levels)
    
    # Course Review Logic (Only if a specific course is selected)
    course_stats = None
    if course_id:
        from .models import Grade, StudentProfile
        from django.db.models import Sum, Avg, Count
        
        selected_course = Course.objects.filter(id=course_id).first()
        if selected_course:
            # 1. Total Max Marks available for this course
            segments = AssessmentSegment.objects.filter(course_id=course_id)
            total_max = float(segments.aggregate(Sum('max_marks'))['max_marks__sum'] or 0)
            
            # 2. Student performance aggregation
            # We get all grades for assessments of this course
            all_grades = Grade.objects.filter(assessment__course_id=course_id).select_related('student', 'student__user')
            
            student_totals = {}
            for g in all_grades:
                s_id = g.student.id
                if s_id not in student_totals:
                    student_totals[s_id] = {
                        'student': g.student,
                        'total_earned': 0,
                        'max_possible': total_max,
                    }
                student_totals[s_id]['total_earned'] += float(g.score)
            
            # 3. Calculate metrics
            total_students_list = list(student_totals.values())
            for s in total_students_list:
                s['percentage'] = (s['total_earned'] / s['max_possible'] * 100) if s['max_possible'] > 0 else 0
                s['passed'] = s['percentage'] >= 50
            
            passed_students = [s for s in total_students_list if s['passed']]
            failed_students = [s for s in total_students_list if not s['passed']]
            
            # Average marks
            avg_marks = float(all_grades.aggregate(Avg('score'))['score__avg'] or 0) if all_grades.exists() else 0
            # Alternative: average of total totals
            avg_total_earned = sum(s['total_earned'] for s in total_students_list) / len(total_students_list) if total_students_list else 0
            
            # Top 10
            top_10 = sorted(total_students_list, key=lambda x: x['total_earned'], reverse=True)[:10]
            
            course_stats = {
                'course_obj': selected_course,
                'total_max': total_max,
                'avg_percentage': round((avg_total_earned / total_max * 100) if total_max > 0 else 0, 1),
                'avg_marks': round(avg_total_earned, 1),
                'top_10': top_10,
                'failed_count': len(failed_students),
                'passed_count': len(passed_students),
                'total_students': len(total_students_list),
                'pass_rate': round((len(passed_students) / len(total_students_list) * 100) if total_students_list else 0, 1)
            }

    return render(request, 'demo/dean_assessment_list.html', {
        'assessments': assessments,
        'levels': levels,
        'courses': courses,
        'shifts': Classroom.SHIFT_CHOICES,
        'types': AssessmentSegment.TYPE_CHOICES,
        'selected_shift': shift,
        'selected_level': level_id,
        'selected_course': course_id,
        'selected_type': assessment_type,
        'course_stats': course_stats,
    })


@login_required
@dean_required
def manage_users(request):
    if not has_assistant_permission(request.user, 'can_manage_users'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dean_dashboard')
        
    search_query = request.GET.get('search', '').strip()
    role_filter = request.GET.get('role', '')
    profile_filter = request.GET.get('filter', '')

    all_users = User.objects.all()
    # Compute counts using Python (since is_profile_complete is a property)
    all_users_list = list(all_users)
    incomplete_count = sum(1 for u in all_users_list if not u.is_profile_complete)
    complete_count = len(all_users_list) - incomplete_count

    users = User.objects.all().order_by('-date_joined')

    if search_query:
        users = users.filter(
            models.Q(username__icontains=search_query) |
            models.Q(first_name__icontains=search_query) |
            models.Q(last_name__icontains=search_query) |
            models.Q(email__icontains=search_query)
        )

    if role_filter:
        users = users.filter(role=role_filter)

    # Filter for incomplete profiles via Python
    if profile_filter == 'incomplete':
        users = [u for u in users if not u.is_profile_complete]

    return render(request, 'demo/manage_users.html', {
        'users': users,
        'roles': User.ROLE_CHOICES,
        'search_query': search_query,
        'role_filter': role_filter,
        'incomplete_count': incomplete_count,
        'complete_count': complete_count,
    })

@login_required
@dean_required
def edit_user_admin(request, user_id):
    if not has_assistant_permission(request.user, 'can_manage_users'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('manage_users')
        
    target_user = get_object_or_404(User, id=user_id)
    if request.method == 'POST':
        action = request.POST.get('action')
        
        if action == 'update':
            new_username = request.POST.get('username')
            new_email = request.POST.get('email')
            
            # Uniqueness check
            if User.objects.filter(username=new_username).exclude(id=target_user.id).exists():
                messages.error(request, f"Username '{new_username}' is already taken.")
            elif User.objects.filter(email=new_email).exclude(id=target_user.id).exists():
                messages.error(request, f"Email '{new_email}' is already registered to another account.")
            else:
                target_user.username = new_username
                target_user.email = new_email
                target_user.phone = request.POST.get('phone')
                target_user.gender = request.POST.get('gender')
                target_user.role = request.POST.get('role')
                target_user.save()
                messages.success(request, f"User {target_user.username} updated.")
            
        elif action == 'toggle_active':
            target_user.is_active = not target_user.is_active
            target_user.save()
            status = "activated" if target_user.is_active else "deactivated"
            messages.success(request, f"User {target_user.username} {status}.")
            
        elif action == 'reset_password':
            if not has_assistant_permission(request.user, 'can_reset_password'):
                messages.error(request, "Access denied. 'Reset Password' permission required.")
                return redirect('manage_users')
                
            # requested logic: current_username + 123
            new_password = f"{target_user.username}123"
            target_user.set_password(new_password)
            target_user.save()
            messages.success(request, f"Password reset to '{new_password}' for {target_user.username}.")
            
        elif action == 'delete':
            username = target_user.username
            target_user.delete()
            messages.success(request, f"User {username} deleted.")
            return redirect('manage_users')
            
        return redirect('manage_users')

    return render(request, 'demo/edit_user_admin.html', {'target_user': target_user, 'roles': User.ROLE_CHOICES})

@login_required
def send_notification(request):
    if not has_assistant_permission(request.user, 'can_send_notifications'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dashboard')
        
    if request.method == 'POST':
        title = request.POST.get('title')
        purpose = request.POST.get('purpose')
        details = request.POST.get('details')
        target_role = request.POST.get('target_role')
        
        if not title or not details or not target_role:
            messages.error(request, "Please fill in all required fields.")
            return redirect('send_notification')
            
        # Determine target users
        if target_role == 'ALL':
            target_users = User.objects.filter(is_active=True).exclude(id=request.user.id)
        elif target_role in ['STUDENT', 'TEACHER']:
            target_users = User.objects.filter(role=target_role, is_active=True)
        else:
            messages.error(request, "Invalid target selection.")
            return redirect('send_notification')
            
        # Bulk create notifications for efficiency
        notifications = [
            Notification(
                user=user,
                title=title,
                purpose=purpose,
                message=details,
                notification_type='ANNOUNCEMENT'
            ) for user in target_users
        ]
        
        if notifications:
            Notification.objects.bulk_create(notifications)
            
            # Blast Emails
            from .utils import send_announcement_email
            email_success, email_msg = send_announcement_email(
                user_list=target_users,
                subject=f"New Announcement: {title}",
                title=title,
                body=details
            )
            
            if email_success:
                messages.success(request, f"Successfully sent in-app notification and emails to {len(notifications)} users.")
            else:
                messages.success(request, f"In-app notifications sent to {len(notifications)} users.")
                messages.warning(request, f"Email blast failed: {email_msg}")
        else:
            messages.warning(request, "No matching users found to send notification.")
            
        return redirect('send_notification')
        
    return render(request, 'demo/send_notification.html')

@login_required
@dean_required
def view_course_outline_dean(request, course_id):
    if not has_assistant_permission(request.user, 'can_manage_courses'):
        messages.error(request, "Access denied. Specific permission required.")
        return redirect('dean_dashboard')
        
    """Dean's view of the curriculum."""
    course = get_object_or_404(Course, id=course_id)
    outline = CourseOutline.objects.filter(course=course).first()
    documents = outline.documents.all().order_by('-uploaded_at') if outline else []
    
    return render(request, 'demo/course_outline_detail.html', {
        'course': course,
        'outline': outline,
        'documents': documents,
        'is_dean': True
    })



@login_required
def dean_staff_attendance(request):
    if request.user.role not in ['DEAN', 'ASSISTANCE_DEAN']:
        messages.error(request, "Access denied.")
        return redirect('dashboard')
    
    # Assistant Dean check
    if request.user.role == 'ASSISTANCE_DEAN':
        perm = getattr(request.user, 'assistant_dean_permissions', None)
        if not perm or not perm.can_manage_staff:
            messages.error(request, "You do not have permission to view staff attendance.")
            return redirect('dashboard')

    from django.utils import timezone
    from datetime import datetime
    import pytz
    
    from datetime import datetime as dt_mod, time as time_mod
    
    # Use Riyadh timezone consistently
    riyadh_tz = pytz.timezone('Asia/Riyadh')
    config = SystemConfiguration.objects.first()
    if not config:
        config = SystemConfiguration.objects.create()
    
    # Get date from request, default to today
    date_str = request.GET.get('date')
    if date_str:
        try:
            selected_date = dt_mod.strptime(date_str, '%Y-%m-%d').date()
        except ValueError:
            selected_date = timezone.now().astimezone(riyadh_tz).date()
    else:
        selected_date = timezone.now().astimezone(riyadh_tz).date()
        
    # Robust filtering using range instead of __date (to avoid MySQL timezone lookup issues)
    start_of_day = riyadh_tz.localize(dt_mod.combine(selected_date, time_mod.min))
    end_of_day = riyadh_tz.localize(dt_mod.combine(selected_date, time_mod.max))
    
    # Filter for selected date's records
    all_records = StaffAttendanceRecord.objects.all().order_by('-timestamp')
    filtered_records = all_records.filter(timestamp__range=(start_of_day, end_of_day))
    
    # Statistics based on filtered data
    total_count = filtered_records.count()
    on_campus_count = filtered_records.filter(status='PRESENT').count()
    late_count = filtered_records.filter(status='LATE').count()
    
    # ---- Absent Staff Calculation ----
    # Get all staff who are teachers/deans/assistants
    all_staff = User.objects.filter(
        role__in=['TEACHER', 'DEAN', 'ASSISTANCE_DEAN']
    ).order_by('first_name', 'last_name')
    
    # Users who already submitted a record today
    attended_user_ids = set(filtered_records.values_list('user_id', flat=True))
    # Find day code for the selected date
    day_map = {0: 'MON', 1: 'TUE', 2: 'WED', 3: 'THU', 4: 'FRI', 5: 'SAT', 6: 'SUN'}
    day_code = day_map.get(selected_date.weekday())
    
    import pytz
    from datetime import datetime as dtmod, timedelta as tdelta

    riyadh_tz2 = pytz.timezone('Asia/Riyadh')

    # Build map: (teacher_id, shift) -> first session of that shift today
    todays_sessions = DailySession.objects.filter(
        day_of_week=day_code
    ).select_related('course', 'classroom', 'classroom__level').order_by('start_time')
    
    # shift_sessions_map[(teacher_id, shift)] = first session of that shift
    shift_sessions_map = {}
    for s in todays_sessions:
        key = (s.teacher_id, s.classroom.shift)
        if key not in shift_sessions_map:
            shift_sessions_map[key] = s

    def get_shift_window(first_session_obj):
        """Return (window_start, window_end) as aware datetimes for a shift's first session."""
        session_start = riyadh_tz2.localize(
            dtmod.combine(selected_date, first_session_obj.start_time)
        )
        win_start = session_start - tdelta(minutes=config.staff_attendance_start_buffer)
        win_end   = session_start + tdelta(minutes=config.staff_attendance_late_end)
        return win_start, win_end

    # Enrich filtered_records: find which shift each scan belongs to
    enriched_records = []
    for record in filtered_records.select_related('user'):
        # Find the teacher's shift's first session that this timestamp falls in
        matched_session = None
        for (tid, shift), sess in shift_sessions_map.items():
            if tid != record.user_id:
                continue
            win_start, win_end = get_shift_window(sess)
            if win_start <= record.timestamp <= win_end:
                matched_session = sess
                break
        # Fallback: if not in any window, show their overall first session
        if not matched_session:
            for (tid, shift), sess in shift_sessions_map.items():
                if tid == record.user_id:
                    matched_session = sess
                    break
        enriched_records.append({
            'record': record,
            'first_session': matched_session,
        })

    # Build a set of (teacher_id, shift) combos that DID scan in that shift's window
    covered_shift_keys = set()
    for record in filtered_records.select_related('user'):
        for (tid, shift), sess in shift_sessions_map.items():
            if tid != record.user_id:
                continue
            win_start, win_end = get_shift_window(sess)
            if win_start <= record.timestamp <= win_end:
                covered_shift_keys.add((tid, shift))

    # Build absent_staff: one entry per (teacher, shift) that is uncovered
    absent_staff = []
    now_riyadh = timezone.now().astimezone(riyadh_tz)
    is_today_view = (selected_date == now_riyadh.date())

    for (teacher_id, shift), first_sess in shift_sessions_map.items():
        if (teacher_id, shift) in covered_shift_keys:
            continue  # This shift is covered

        # For today's view, only mark as absent after first session has fully ended.
        if is_today_view:
            first_session_end_dt = riyadh_tz.localize(
                dtmod.combine(selected_date, first_sess.end_time)
            )
            if now_riyadh <= first_session_end_dt:
                continue

        # Find the user object
        staff_user = next((u for u in all_staff if u.id == teacher_id), None)
        if staff_user is None:
            continue
        absent_staff.append({
            'user': staff_user,
            'first_session': first_sess,
            'shift': shift,
        })

    absent_count = len(absent_staff)
    
    return render(request, 'demo/dean_staff_attendance.html', {
        'records': enriched_records,
        'total_count': total_count,
        'on_campus_count': on_campus_count,
        'late_count': late_count,
        'absent_staff': absent_staff,
        'absent_count': absent_count,
        'selected_date': selected_date,
        'header_title': f'Staff Attendance: {selected_date.strftime("%B %d, %Y")}'
    })
