from django.shortcuts import render, redirect
from django.db import models
from django.contrib.auth.decorators import login_required
from functools import wraps
from django.contrib import messages

def student_required(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if request.user.role != 'STUDENT' and request.user.role != 'DEVELOPER':
            messages.error(request, "Access denied.")
            return redirect('dashboard')
        return view_func(request, *args, **kwargs)
    return wrapper

from django.utils import timezone
from datetime import datetime, timedelta, date
from .models import ExamSession, DailySession, Semester, Course, SystemConfiguration, StudentProfile, AttendanceSession, AttendanceRecord, AssessmentSegment, AssessmentSubmission, SubmissionFile, Grade, CourseOutline, CourseDocument, ShiftRequest
from django.http import JsonResponse
from django.shortcuts import get_object_or_404

def _resolve_semester(request):
    semesters = Semester.objects.all().order_by('-start_date', '-created_at')
    current_semester = semesters.filter(is_current=True).first()
    sem_id = request.GET.get('semester_id')
    selected_semester = current_semester
    if sem_id:
        selected_semester = semesters.filter(id=sem_id).first() or current_semester
    return selected_semester, semesters

@login_required
@student_required
def student_dashboard(request):
    current_semester = Semester.objects.filter(is_current=True).first()
    student_profile = getattr(request.user, 'student_profile', None)
    config = SystemConfiguration.objects.first()
    if not config:
        config = SystemConfiguration.objects.create()

    exams = ExamSession.objects.none()
    sessions = DailySession.objects.none()
    upcoming_exam = None

    today = timezone.localdate()
    two_weeks_later = today + timedelta(days=14)
    upcoming_exam = None

    if student_profile and current_semester:
        # Fetch exams for student's classroom in the current semester
        all_exams = ExamSession.objects.filter(
            semester=current_semester,
            classroom=student_profile.classroom
        ).select_related('course', 'classroom').order_by('date', 'start_time')
        
        # Filter to only show upcoming and current exams (today and future)
        exams = all_exams.filter(date__gte=today)
        
        # Check for upcoming reminder (less than 2 weeks)
        upcoming_exam = exams.filter(date__range=[today, two_weeks_later]).first()

        # Fetch daily sessions for student's classroom
        sessions = DailySession.objects.filter(
            classroom=student_profile.classroom
        ).select_related('course', 'teacher').order_by('day_of_week', 'session_number')

    work_days_list = config.get_work_days_list()
    work_days_names = [(day, dict(DailySession.DAY_CHOICES).get(day, day)) for day in work_days_list]
    
    active_slots = config.morning_session_slots
    if student_profile and getattr(student_profile, 'classroom', None):
        if student_profile.classroom.shift == 'AFTERNOON':
            active_slots = config.afternoon_session_slots
        elif student_profile.classroom.shift == 'FRESH':
            active_slots = config.fresh_session_slots
            
    session_slots_range = range(1, active_slots + 1)

    attendance_data = None
    if student_profile:
        attendance_data = student_profile.get_attendance_stats()

    return render(request, 'demo/student_dashboard.html', {
        'exams': exams[:5], # Show only next 5 in dash
        'upcoming_exam': upcoming_exam,
        'sessions': sessions,
        'config': config,
        'work_days_names': work_days_names,
        'session_slots_range': session_slots_range,
        'attendance_data': attendance_data
    })

@login_required
@student_required
def student_exams(request):
    selected_semester, semesters = _resolve_semester(request)
    student_profile = getattr(request.user, 'student_profile', None)
    
    if not student_profile:
        messages.error(request, "Student profile not found.")
        return redirect('dashboard')

    exams = ExamSession.objects.filter(
        semester=selected_semester,
        classroom=student_profile.classroom
    ).select_related('course', 'classroom').order_by('date', 'start_time')

    # Split into upcoming and past
    today = timezone.localdate()
    upcoming_exams = exams.filter(date__gte=today)
    past_exams = exams.filter(date__lt=today).order_by('-date')

    return render(request, 'demo/my_exam_schedule.html', {
        'upcoming_exams': upcoming_exams,
        'past_exams': past_exams,
        'current_semester': selected_semester,
        'selected_semester': selected_semester,
        'semesters': semesters
    })

@login_required
@student_required
def my_courses(request):
    student_profile = getattr(request.user, 'student_profile', None)
    selected_semester, semesters = _resolve_semester(request)
    if not student_profile:
        messages.error(request, "Student profile not found.")
        return redirect('dashboard')
        
    # Find all unique courses assigned to this classroom in the daily schedule
    sessions = DailySession.objects.filter(
        classroom=student_profile.classroom,
        course__semester=selected_semester
    ).select_related('course', 'teacher').order_by('course__name')
    
    # Deduplicate courses and associate with teachers
    courses_data = {}
    for session in sessions:
        if session.course_id not in courses_data:
            courses_data[session.course_id] = {
                'course': session.course,
                'teacher': session.teacher
            }
    
    return render(request, 'demo/student_courses.html', {
        'courses_list': courses_data.values(),
        'student_profile': student_profile,
        'selected_semester': selected_semester,
        'semesters': semesters
    })

@login_required
@student_required
def my_schedule(request):
    student_profile = getattr(request.user, 'student_profile', None)
    selected_semester, semesters = _resolve_semester(request)
    config = SystemConfiguration.objects.first()
    if not config:
        config = SystemConfiguration.objects.create()
        
    if not student_profile:
        messages.error(request, "Student profile not found.")
        return redirect('dashboard')

    # Get sessions for student's classroom
    sessions = DailySession.objects.filter(
        classroom=student_profile.classroom,
        course__semester=selected_semester
    ).select_related('course', 'teacher')
    
    # Structure into list of rows for easier template rendering
    sessions_dict = {} # {day: {slot_num: session}}
    for session in sessions:
        if session.day_of_week not in sessions_dict:
            sessions_dict[session.day_of_week] = {}
        sessions_dict[session.day_of_week][session.session_number] = session

    # Determine slots count
    if student_profile.classroom.shift == 'AFTERNOON':
        active_slots = config.afternoon_session_slots
    elif student_profile.classroom.shift == 'FRESH':
        active_slots = config.fresh_session_slots
    else:
        active_slots = config.morning_session_slots

    session_slots_range = range(1, active_slots + 1)
    work_days_list = config.get_work_days_list()
    work_days_names = [(day, dict(DailySession.DAY_CHOICES).get(day, day)) for day in work_days_list]
    
    # Structure into list of rows (Days as rows, Slots as columns)
    session_slots_range = range(1, active_slots + 1)
    work_days_names = [(day, dict(DailySession.DAY_CHOICES).get(day, day)) for day in work_days_list]
    
    schedule_rows = []
    for day_code, day_name in work_days_names:
        day_sessions = []
        for slot_num in session_slots_range:
            session = sessions_dict.get(day_code, {}).get(slot_num)
            day_sessions.append(session)
        schedule_rows.append({
            'day_name': day_name,
            'day_code': day_code,
            'sessions': day_sessions
        })

    return render(request, 'demo/student_schedule.html', {
        'schedule_rows': schedule_rows,
        'session_slots_range': session_slots_range,
        'student_profile': student_profile,
        'config': config,
        'selected_semester': selected_semester,
        'semesters': semesters
    })

@login_required
@student_required
def my_attendance(request):
    if not hasattr(request.user, 'student_profile'):
        messages.error(request, "Student profile not found.")
        return redirect('dashboard')
        
    student_profile = request.user.student_profile
    
    # 1. Get all courses the student is taking (through their classroom's daily schedule)
    classroom = student_profile.classroom
    if not classroom:
        return render(request, 'demo/student_attendance.html', {'course_stats': [], 'history': []})
        
    # Use the refactored model method
    attendance_data = student_profile.get_attendance_stats()
    
    if not attendance_data:
        messages.error(request, "No active semester found. Attendance tracking requires a started semester.")
        return render(request, 'demo/student_attendance.html', {'course_stats': [], 'history': [], 'leaves': []})

    # Prepare final context
    context = {
        'course_stats': attendance_data['course_stats'],
        'history': attendance_data['history'][:15], # Only show 15 most recent for UI
        'leaves': attendance_data['leaves'],
        'overall_totals': attendance_data['overall_totals'],
        'attendance_data': attendance_data,
        'student_profile': student_profile,
    }

    return render(request, 'demo/student_attendance.html', context)

    return render(request, 'demo/student_attendance.html', context)

@login_required
@student_required
def my_assessments(request):
    """View to see all assessments for the student's current courses."""
    student_profile = request.user.student_profile
    selected_semester, semesters = _resolve_semester(request)
    
    if not selected_semester:
        return render(request, 'demo/student_assessments.html', {'assessments_data': [], 'semesters': semesters})

    # Get courses for this student's classroom
    courses = Course.objects.filter(
        daily_sessions__classroom=student_profile.classroom,
        semester=selected_semester
    ).distinct()
    
    # Filter by teacher too? No, all assessments for these courses.
    assessments = AssessmentSegment.objects.filter(course__in=courses).select_related('course', 'teacher')
    
    assessments_data = []
    for assessment in assessments:
        # Get the latest active submission (not rejected)
        submission = AssessmentSubmission.objects.filter(
            assessment=assessment
        ).filter(
            models.Q(student=student_profile) | models.Q(group_members=student_profile)
        ).exclude(status='REJECTED').order_by('-submitted_at').first()
        
        # If no active submission, look for a rejected one to show feedback
        if not submission:
            submission = AssessmentSubmission.objects.filter(
                assessment=assessment
            ).filter(
                models.Q(student=student_profile) | models.Q(group_members=student_profile)
            ).filter(status='REJECTED').order_by('-submitted_at').first()
            
        grade = Grade.objects.filter(assessment=assessment, student=student_profile).first()
        
        assessments_data.append({
            'assessment': assessment,
            'submission': submission,
            'grade': grade,
            'is_overdue': assessment.due_date and assessment.due_date < timezone.now() and not submission
        })

    return render(request, 'demo/student_assessments.html', {
        'assessments_data': assessments_data,
        'selected_semester': selected_semester,
        'semesters': semesters
    })

@login_required
@student_required
def submit_assessment(request, assessment_id):
    """View to submit an individual or group assessment."""
    student_profile = request.user.student_profile
    assessment = get_object_or_404(AssessmentSegment, id=assessment_id)
    
    # Verify student is in the course
    if not DailySession.objects.filter(classroom=student_profile.classroom, course=assessment.course).exists():
        messages.error(request, "Access denied. You are not enrolled in this course.")
        return redirect('my_assessments')

    # Check if already submitted (ignoring rejected ones)
    existing_active = AssessmentSubmission.objects.filter(
        assessment=assessment
    ).filter(
        models.Q(student=student_profile) | models.Q(group_members=student_profile)
    ).exclude(status='REJECTED').exists()
    
    if existing_active:
        messages.warning(request, "You have already submitted this assessment.")
        return redirect('my_assessments')

    # Find the most recent rejected submission for pre-filling group members
    rejected_submission = AssessmentSubmission.objects.filter(
        assessment=assessment,
        student=student_profile,
        status='REJECTED'
    ).order_by('-submitted_at').first()
    
    prev_members = []
    if rejected_submission and assessment.is_group:
        prev_members = rejected_submission.group_members.all()

    if request.method == 'POST':
        files = request.FILES.getlist('files')
        text = request.POST.get('text_content')
        
        submission = AssessmentSubmission.objects.create(
            assessment=assessment,
            student=student_profile,
            text_content=text
        )
        
        # Save all uploaded files
        for f in files:
            SubmissionFile.objects.create(
                submission=submission,
                file=f,
                original_name=f.name
            )
        
        if assessment.is_group:
            member_ids = request.POST.getlist('member_ids')
            for m_id in member_ids:
                if not m_id: continue
                member = StudentProfile.objects.filter(student_id=m_id, classroom=student_profile.classroom).first()
                if member and member != student_profile:
                    m_exists = AssessmentSubmission.objects.filter(assessment=assessment, student=member).exclude(status='REJECTED').exists() or \
                               AssessmentSubmission.objects.filter(assessment=assessment, group_members=member).exclude(status='REJECTED').exists()
                    if not m_exists:
                        submission.group_members.add(member)
        
        messages.success(request, "Submission uploaded successfully!")
        return redirect('my_assessments')

    return render(request, 'demo/student_submit_assessment.html', {
        'assessment': assessment,
        'prev_members': prev_members,
        'rejected_submission': rejected_submission
    })

@login_required
def search_student_ajax(request):
    """AJAX helper to find student name by ID for group submission, with validation for existing submissions."""
    student_id = request.GET.get('student_id')
    assessment_id = request.GET.get('assessment_id')
    
    if not student_id:
        return JsonResponse({'success': False, 'message': 'No student ID provided.'})
    
    student = StudentProfile.objects.filter(student_id=student_id).select_related('user').first()
    if not student:
        return JsonResponse({'success': False, 'message': 'Student not found.'})
    
    # Validation: Prevent students from searching for themselves as partners
    if student.user == request.user:
        return JsonResponse({
            'success': False, 
            'message': 'You are already added; find another partners.'
        })
    
    # If assessment_id is provided, check for existing submissions
    if assessment_id:
        assessment = get_object_or_404(AssessmentSegment, id=assessment_id)
        # Check if student already submitted or is part of a non-rejected submission
        # We exclude REJECTED status so they can be re-added if their previous submission was rejected
        is_submitted = AssessmentSubmission.objects.filter(assessment=assessment, student=student).exclude(status='REJECTED').exists() or \
                       AssessmentSubmission.objects.filter(assessment=assessment, group_members=student).exclude(status='REJECTED').exists()
        
        if is_submitted:
            return JsonResponse({
                'success': False, 
                'message': f"{student.user.get_full_name()} is in another group and submitted."
            })

    return JsonResponse({
        'success': True,
        'name': student.user.get_full_name(),
        'id': student.student_id
    })

@login_required
@student_required
def my_grades(request):
    """View to see aggregated grades in 4-column format per course."""
    from .models import Grade, AssessmentSegment, DailySession, Course
    student_profile = request.user.student_profile
    selected_semester, semesters = _resolve_semester(request)
    
    # Get all courses for this student's classroom (MySQL compatible)
    course_ids = DailySession.objects.filter(
        classroom=student_profile.classroom,
        course__semester=selected_semester
    ).values_list('course', flat=True).distinct()
    courses = Course.objects.filter(id__in=course_ids)
    
    course_grades = []
    for course in courses:
        assessments = AssessmentSegment.objects.filter(course=course, classroom=student_profile.classroom)
        
        quiz_assign_score = 0
        mid_score = 0
        final_score = 0
        
        student_grades = Grade.objects.filter(student=student_profile, assessment__in=assessments).select_related('assessment')
        for g in student_grades:
            if g.assessment.type in ['QUIZ', 'ASSIGNMENT']:
                quiz_assign_score += float(g.score)
            elif g.assessment.type == 'MID_EXAM':
                mid_score += float(g.score)
            elif g.assessment.type == 'FINAL_EXAM':
                final_score += float(g.score)
                
        total = quiz_assign_score + mid_score + final_score
        
        course_grades.append({
            'course': course,
            'quiz_assign': quiz_assign_score,
            'mid': mid_score,
            'final': final_score,
            'total': total
        })
    
    return render(request, 'demo/student_grades.html', {
        'course_grades': course_grades,
        'selected_semester': selected_semester,
        'semesters': semesters
    })
@login_required
@student_required
def segmented_assessments(request):
    """Step 1: Show all courses as cards with summary performance."""
    if not hasattr(request.user, 'student_profile'):
        messages.error(request, "Student profile not found.")
        return redirect('dashboard')
        
    student_profile = request.user.student_profile
    selected_semester, semesters = _resolve_semester(request)
    courses = Course.objects.filter(
        daily_sessions__classroom=student_profile.classroom,
        semester=selected_semester
    ).distinct()
    
    course_summaries = []
    for course in courses:
        segments = AssessmentSegment.objects.filter(
            course=course, 
            classroom=student_profile.classroom
        )
        
        course_earned = 0
        course_total = 0
        
        for segment in segments:
            grade = Grade.objects.filter(assessment=segment, student=student_profile).first()
            course_total += segment.max_marks
            if grade:
                course_earned += grade.score

        if segments.exists():
            course_summaries.append({
                'course': course,
                'course_earned': course_earned,
                'course_total': course_total,
                'percentage': (course_earned / course_total * 100) if course_total > 0 else 0,
                'segment_count': segments.count()
            })

    return render(request, 'demo/student_segmented_assessments.html', {
        'course_summaries': course_summaries,
        'student': student_profile,
        'selected_semester': selected_semester,
        'semesters': semesters
    })

@login_required
@student_required
def course_segmented_details(request, course_id):
    """Step 2: Show detailed segments for a specific course."""
    student_profile = request.user.student_profile
    selected_semester, semesters = _resolve_semester(request)
    course = get_object_or_404(Course, id=course_id, semester=selected_semester)
    
    segments = AssessmentSegment.objects.filter(
        course=course, 
        classroom=student_profile.classroom
    ).order_by('created_at')
    
    segments_data = []
    course_earned = 0
    course_total = 0
    
    for segment in segments:
        grade = Grade.objects.filter(assessment=segment, student=student_profile).first()
        submission = AssessmentSubmission.objects.filter(
            assessment=segment
        ).filter(
            models.Q(student=student_profile) | models.Q(group_members=student_profile)
        ).first()
        
        segments_data.append({
            'segment': segment,
            'grade': grade,
            'submission': submission,
        })
        
        course_total += segment.max_marks
        if grade:
            course_earned += grade.score

    return render(request, 'demo/student_course_segments.html', {
        'course': course,
        'segments_data': segments_data,
        'course_earned': course_earned,
        'course_total': course_total,
        'percentage': (course_earned / course_total * 100) if course_total > 0 else 0,
        'student': student_profile,
        'selected_semester': selected_semester,
        'semesters': semesters
    })

@login_required
@student_required
def view_course_outline(request, course_id):
    """Read-only view for students to see the curriculum."""
    course = get_object_or_404(Course, id=course_id)
    student_profile = getattr(request.user, 'student_profile', None)
    
    if not student_profile:
        messages.error(request, "Student profile not found.")
        return redirect('dashboard')
    
    # Permission: Student must be in a classroom that has this course
    if not DailySession.objects.filter(classroom=student_profile.classroom, course=course).exists() and request.user.role != 'DEVELOPER':
        messages.error(request, "You are not enrolled in this course.")
        return redirect('student_dashboard')
        
    outline = CourseOutline.objects.filter(course=course).first()
    documents = outline.documents.all().order_by('-uploaded_at') if outline else []
    
    return render(request, 'demo/course_outline_detail.html', {
        'course': course,
        'outline': outline,
        'documents': documents
    })


@login_required
@student_required
def shift_selection(request):
    config = SystemConfiguration.objects.first()
    if not config or not config.enable_shift_selection:
        messages.error(request, "Shift selection is not currently available.")
        return redirect('student_dashboard')
    
    student_profile = getattr(request.user, 'student_profile', None)
    if not student_profile:
        messages.error(request, "Student profile not found.")
        return redirect('student_dashboard')
    
    # Check if student already has an approved shift request
    existing_request = ShiftRequest.objects.filter(
        student=student_profile,
        status='APPROVED'
    ).first()
    
    if existing_request:
        messages.info(request, f"You already have an approved shift request for {existing_request.get_requested_shift_display()}.")
        return redirect('student_dashboard')
    
    # Get all pending requests for this student
    pending_requests = ShiftRequest.objects.filter(
        student=student_profile,
        status='PENDING'
    )
    
    if request.method == 'POST':
        requested_shift = request.POST.get('requested_shift')
        reason = request.POST.get('reason')
        reason_detail = request.POST.get('reason_detail', '')
        
        # Validation
        if not requested_shift:
            messages.error(request, "Please select a shift.")
        elif config.require_shift_reason and not reason:
            messages.error(request, "Please provide a reason for your shift selection.")
        elif config.require_work_document and requested_shift == 'AFTERNOON' and not request.FILES.get('work_document'):
            messages.error(request, "Please upload a work document for afternoon shift.")
        else:
            # Check capacity limits
            current_count = ShiftRequest.objects.filter(
                requested_shift=requested_shift,
                status='APPROVED'
            ).count()
            
            limit = None
            if requested_shift == 'MORNING':
                limit = config.morning_shift_limit
            elif requested_shift == 'AFTERNOON':
                limit = config.afternoon_shift_limit
            
            if limit and current_count >= limit:
                messages.warning(request, f"The requested shift has reached its capacity limit ({limit} students). Please provide a strong reason for consideration.")
                # Still allow submission but mark as priority
                is_priority = True
            else:
                is_priority = False
            
            # Create shift request
            shift_request = ShiftRequest.objects.create(
                student=student_profile,
                requested_shift=requested_shift,
                reason=reason,
                reason_detail=reason_detail,
                is_priority=is_priority
            )
            
            # Handle work document upload
            if request.FILES.get('work_document'):
                shift_request.work_document = request.FILES['work_document']
                shift_request.save()
            
            # Auto-approve if enabled
            if config.auto_approve_shifts and shift_request.can_approve():
                shift_request.status = 'APPROVED'
                shift_request.approved_by = User.objects.filter(role='DEAN').first()
                shift_request.approved_at = timezone.now()
                shift_request.save()
                
                # Update student's classroom shift if needed
                if student_profile.classroom.shift != requested_shift:
                    target_classroom = Classroom.objects.filter(
                        shift=requested_shift,
                        level=student_profile.classroom.level
                    ).first()
                    
                    if target_classroom:
                        student_profile.classroom = target_classroom
                        student_profile.save()
                
                messages.success(request, f"Your shift request for {shift_request.get_requested_shift_display()} has been automatically approved!")
            else:
                messages.success(request, "Your shift request has been submitted and is pending approval.")
            
            return redirect('student_dashboard')
    
    # Calculate shift counts for template
    all_shift_requests = ShiftRequest.objects.all()
    morning_approved_count = all_shift_requests.filter(requested_shift='MORNING', status='APPROVED').count()
    afternoon_approved_count = all_shift_requests.filter(requested_shift='AFTERNOON', status='APPROVED').count()
    
    return render(request, 'demo/shift_selection.html', {
        'config': config,
        'pending_requests': pending_requests,
        'existing_request': existing_request,
        'shift_requests': all_shift_requests,
        'morning_approved_count': morning_approved_count,
        'afternoon_approved_count': afternoon_approved_count
    })

