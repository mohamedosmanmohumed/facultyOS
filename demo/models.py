from django.db import models
from django.contrib.auth.models import AbstractUser
from django.utils import timezone
from datetime import datetime, timedelta, date

class User(AbstractUser):
    ROLE_CHOICES = (
        ('DEVELOPER', 'Developer'),
        ('DEAN', 'Dean'),
        ('ASSISTANCE_DEAN', 'Assistance Dean'),
        ('TEACHER', 'Teacher'),
        ('STUDENT', 'Student'),
    )
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='STUDENT')
    must_change_password = models.BooleanField(default=True)
    phone = models.CharField(max_length=15, blank=True, null=True)
    GENDER_CHOICES = (
        ('M', 'Male'),
        ('F', 'Female'),
    )
    gender = models.CharField(max_length=1, choices=GENDER_CHOICES, blank=True, null=True)
    profile_picture = models.ImageField(upload_to='profile_pics/', blank=True, null=True)

    # Email Verification
    email_verified = models.BooleanField(default=False)
    verification_code = models.CharField(max_length=6, blank=True, null=True)
    verification_code_expires = models.DateTimeField(blank=True, null=True)

    def __str__(self):
        return f"{self.username} ({self.get_role_display()})"

    @property
    def is_profile_complete(self):
        """Returns True if all mandatory profile fields are filled and email is verified."""
        return bool(self.email and self.email_verified and self.phone and self.gender and self.profile_picture)

    @property
    def missing_profile_fields(self):
        missing = []
        if not self.email: missing.append('Email')
        elif not self.email_verified: missing.append('Email (Unverified)')
        if not self.phone: missing.append('Phone Number')
        if not self.gender: missing.append('Gender')
        if not self.profile_picture: missing.append('Profile Photo')
        return missing

class Notification(models.Model):
    NOTIFICATION_TYPES = (
        ('PROFILE', 'Profile Completion'),
        ('GENERAL', 'General'),
        ('EXAM', 'Exam'),
        ('SYSTEM', 'System'),
        ('ANNOUNCEMENT', 'Announcement'),
        ('ACADEMIC', 'Academic'),
    )
    user = models.ForeignKey('User', on_delete=models.CASCADE, related_name='notifications')
    title = models.CharField(max_length=200, default="Notification")
    purpose = models.CharField(max_length=200, blank=True, null=True)
    message = models.TextField()
    notification_type = models.CharField(max_length=20, choices=NOTIFICATION_TYPES, default='GENERAL')
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"[{self.notification_type}] {self.user.username}: {self.title}"

class Department(models.Model):
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=10, unique=True)
    description = models.TextField(blank=True, null=True)

    def __str__(self):
        return self.name

class Level(models.Model):
    name = models.CharField(max_length=50)
    order = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Used for automatic level-up. 1=Lower, 10=Higher.")

    def __str__(self):
        return self.name

class Classroom(models.Model):
    SHIFT_CHOICES = (
        ('MORNING', 'Morning'),
        ('AFTERNOON', 'Afternoon'),
        ('FRESH', 'Fresh'),
    )
    name = models.CharField(max_length=50)
    level = models.ForeignKey(Level, on_delete=models.CASCADE, related_name='classrooms')
    shift = models.CharField(max_length=20, choices=SHIFT_CHOICES)

    def __str__(self):
        return f"{self.name} ({self.get_shift_display()})"

class GlobalAttendanceSuspension(models.Model):
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True, help_text="Null means suspension is active")
    reason = models.TextField(blank=True, null=True, default="External system period (Fedena)")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-start_date']

    def __str__(self):
        status = "ACTIVE" if not self.end_date else f"UNTIL {self.end_date}"
        return f"Global Freeze: {self.start_date} {status}"

class StudentProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='student_profile')
    student_id = models.CharField(max_length=20, unique=True)
    department = models.ForeignKey(Department, on_delete=models.CASCADE)
    classroom = models.ForeignKey(Classroom, on_delete=models.CASCADE)
    is_graduated = models.BooleanField(default=False)

    @property
    def expiry_year(self):
        """Calculates graduation/expiry year based on current level and academic year."""
        try:
            config = SystemConfiguration.objects.first()
            if not config or not config.academic_year:
                return None
            
            # Extract end year from "2025-2026" -> 2026
            end_year_str = config.academic_year.split('-')[-1].strip()
            end_year = int(end_year_str)
            
            # Get max level order to determine years remaining
            max_order = Level.objects.all().aggregate(models.Max('order'))['order__max'] or 4
            current_order = self.classroom.level.order or 1
            
            return end_year + (max_order - current_order)
        except:
            return None
    
    def __str__(self):
        return f"{self.user.get_full_name()} - {self.student_id}"


    def get_attendance_stats(self):
        """Calculates attendance stats dynamically from semester start."""
        # Local imports to avoid circular dependency
        from .models import Semester, AttendanceRecord, DailySession
        import pytz
        
        current_semester = Semester.objects.filter(is_current=True).first()
        if not current_semester or not current_semester.start_date:
            return None

        start_date = current_semester.start_date
        today = timezone.localdate()
        now = timezone.now()
        
        # 2. Get all scheduled sessions for this classroom
        classroom_sessions = DailySession.objects.filter(classroom=self.classroom).select_related('course', 'teacher')
        
        # 3. Get all absent and late records for this student in the current semester
        absent_records = AttendanceRecord.objects.filter(
            student=self,
            status__in=['A', 'L'],
            attendance_session__date__gte=start_date,
            attendance_session__date__lte=today,
            attendance_session__daily_session__in=classroom_sessions
        ).select_related('attendance_session', 'attendance_session__daily_session')
        
        # Map Absences/Lates for easy lookup: { (daily_session_id, date): status }
        status_map = { (r.attendance_session.daily_session_id, r.attendance_session.date): r.status for r in absent_records }
        
        # 4. Calculate conducted sessions dynamically from start_date to today
        course_stats_dict = {}
        history = []
        leaves = []
        
        # Map day codes to weekday integers (Django/Python weekday: Mon=0, Sun=6, so SAT=5)
        day_map = {'MON': 0, 'TUE': 1, 'WED': 2, 'THU': 3, 'FRI': 4, 'SAT': 5, 'SUN': 6}
        
        # Pre-initialize stats for all courses in schedule
        for s in classroom_sessions:
            if s.course.id not in course_stats_dict:
                course_stats_dict[s.course.id] = {
                    'course': s.course,
                    'conducted': 0,
                    'attended': 0,
                    'absent': 0,
                    'percentage': 100,
                    'status_color': 'emerald'
                }

        curr = start_date
        end_limit = current_semester.end_date if current_semester.end_date else today
        if end_limit > today:
            end_limit = today
            
        riyadh_tz = pytz.timezone('Asia/Riyadh')
        
        # 5. Fetch all global suspensions affecting the current range
        global_suspensions = list(GlobalAttendanceSuspension.objects.filter(
            models.Q(end_date__isnull=True) | models.Q(end_date__gte=start_date),
            start_date__lte=end_limit
        ))
        
        while curr <= end_limit:
            # Check if current day is globally suspended
            is_suspended = any(
                s.start_date <= curr and (s.end_date is None or s.end_date >= curr)
                for s in global_suspensions
            )
            if is_suspended:
                curr += timedelta(days=1)
                continue

            weekday_int = curr.weekday()
            day_code = next((k for k, v in day_map.items() if v == weekday_int), None)
            
            sessions_today = [s for s in classroom_sessions if s.day_of_week == day_code]
            
            for sess in sessions_today:
                if curr == today:
                    session_end_dt = riyadh_tz.localize(datetime.combine(today, sess.end_time))
                    if now < session_end_dt:
                        continue

                stats = course_stats_dict[sess.course.id]
                stats['conducted'] += 1
                
                record_status = status_map.get((sess.id, curr))
                if record_status == 'A':
                    stats['absent'] += 1
                    stats['display_absent'] = stats.get('display_absent', 0) + 1
                    status = 'A'
                    leaves.append({
                        'date': curr,
                        'course': sess.course.name,
                        'session_number': sess.session_number,
                        'start_time': sess.start_time,
                        'end_time': sess.end_time,
                        'teacher': sess.teacher.get_full_name()
                    })
                elif record_status == 'L':
                    # Late counts as 0.5 present, 0.5 absent for PERCENTAGE
                    stats['attended'] += 0.5
                    stats['absent'] += 0.5
                    # BUT for display, counts as 1 present
                    stats['display_attended'] = stats.get('display_attended', 0) + 1
                    stats['display_absent'] = stats.get('display_absent', 0)
                    status = 'L'
                else:
                    stats['attended'] += 1
                    stats['display_attended'] = stats.get('display_attended', 0) + 1
                    status = 'P'
                
                history.append({
                    'date': curr,
                    'course': sess.course.name,
                    'session_number': sess.session_number,
                    'status': status,
                })
                
            curr += timedelta(days=1)
        
        history.sort(key=lambda x: x['date'], reverse=True)
        
        # Calculate overall totals for Pie Chart
        total_p = sum(1 for h in history if h['status'] == 'P')
        total_a = sum(1 for h in history if h['status'] == 'A')
        total_l = sum(1 for h in history if h['status'] == 'L')
        
        for stats in course_stats_dict.values():
            if stats['conducted'] > 0:
                pct = (stats['attended'] / stats['conducted']) * 100
                stats['percentage'] = round(pct)
                if pct <= 75:
                    stats['status_color'] = 'red'
                
                # Ensure display values are initialized
                if 'display_attended' not in stats: stats['display_attended'] = 0
                if 'display_absent' not in stats: stats['display_absent'] = 0

        return {
            'course_stats': list(course_stats_dict.values()),
            'history': history,
            'leaves': leaves,
            'overall_totals': {
                'presents': total_p,
                'absences': total_a,
                'lates': total_l,
                'total': total_p + total_a + total_l
            }
        }

    def get_academic_stats(self):
        """
        Calculates academic performance across all courses using ALL assessments
        linked to the student's classroom. Ungraded assessments count as 0 earned
        but still contribute full max_marks to the total, ensuring an honest percentage.
        """
        from .models import Grade, AssessmentSegment

        # 1. Get all assessments for this student's classroom
        all_assessments = AssessmentSegment.objects.filter(
            classroom=self.classroom
        ).select_related('course')

        # 2. Get all existing grades for this student (keyed by assessment id)
        grade_map = {
            g.assessment_id: float(g.score)
            for g in Grade.objects.filter(student=self)
        }

        # 3. Build course data structure using EVERY assessment
        course_data = {}
        for a in all_assessments:
            c_id = a.course.id
            if c_id not in course_data:
                course_data[c_id] = {
                    'course': a.course,
                    'segments': {
                        'QUIZ':       {'earned': 0, 'max': 0, 'items': []},
                        'ASSIGNMENT': {'earned': 0, 'max': 0, 'items': []},
                        'MID_EXAM':   {'earned': 0, 'max': 0, 'items': []},
                        'FINAL_EXAM': {'earned': 0, 'max': 0, 'items': []},
                    },
                    'total_earned': 0,
                    'total_max': 0,
                }

            earned = grade_map.get(a.id, None)  # None means no grade yet
            max_marks = float(a.max_marks)
            earned_value = earned if earned is not None else 0.0
            is_graded = earned is not None

            seg = course_data[c_id]['segments'][a.type]
            seg['earned'] += earned_value
            seg['max'] += max_marks
            seg['items'].append({
                'name': a.name,
                'earned': earned_value,
                'max': max_marks,
                'is_graded': is_graded,
            })

            course_data[c_id]['total_earned'] += earned_value
            course_data[c_id]['total_max'] += max_marks

        # 4. Calculate percentages
        for c_id, data in course_data.items():
            for s_type, s_data in data['segments'].items():
                s_data['percentage'] = round(
                    (s_data['earned'] / s_data['max']) * 100
                ) if s_data['max'] > 0 else 0

            data['overall_percentage'] = round(
                (data['total_earned'] / data['total_max']) * 100
            ) if data['total_max'] > 0 else 0

        return list(course_data.values())

    def get_system_usage_stats(self):
        """Returns simple system usage metrics."""
        return {
            'last_login': self.user.last_login,
            'is_active': self.user.is_active,
            'date_joined': self.user.date_joined,
            'profile_complete': self.user.is_profile_complete
        }

    def get_overall_status(self):
        """Determines holistic student standing."""
        att_stats = self.get_attendance_stats()
        acad_stats = self.get_academic_stats()
        
        avg_att = 100
        if att_stats and att_stats['course_stats']:
            avg_att = sum(c['percentage'] for c in att_stats['course_stats']) / len(att_stats['course_stats'])
            
        avg_acad = 0
        if acad_stats:
            avg_acad = sum(c['overall_percentage'] for c in acad_stats) / len(acad_stats)
        
        # Logic for status
        if avg_att >= 90 and avg_acad >= 80:
            return {'label': 'EXCELLENT', 'color': 'emerald', 'desc': 'Outstanding performance and attendance.'}
        elif avg_att >= 75 and avg_acad >= 60:
            return {'label': 'GOOD', 'color': 'blue', 'desc': 'Steady progress with acceptable attendance.'}
        elif avg_att < 75 or avg_acad < 40:
            if avg_att < 50 or avg_acad < 25:
                return {'label': 'CRITICAL', 'color': 'red', 'desc': 'Immediate intervention required. High risk of failure.'}
            return {'label': 'AT RISK', 'color': 'amber', 'desc': 'Declining performance or attendance issues noticed.'}
        
        return {'label': 'NEUTRAL', 'color': 'slate', 'desc': 'Standard standing with baseline metrics.'}

class SystemConfiguration(models.Model):
    faculty_name = models.CharField(max_length=255, default='Faculty of Information Technology')
    university_name = models.CharField(max_length=255, default='Global University')
    logo = models.ImageField(upload_to='system/', blank=True, null=True)
    university_logo = models.ImageField(upload_to='system/university/', blank=True, null=True)
    academic_year = models.CharField(max_length=20, default='2025-2026')
    
    # Campus Location for Geo-Fencing
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    
    # SMTP Configuration
    smtp_email = models.EmailField(blank=True, null=True, help_text="Gmail address for sending system emails")
    smtp_password = models.CharField(max_length=100, blank=True, null=True, help_text="Gmail App Password")
    
    # Weekly Schedule Configuration
    work_days = models.CharField(max_length=200, default="SAT,SUN,MON,TUE,WED,THU")
    
    # Morning Shift Configuration
    morning_session_slots = models.PositiveIntegerField(default=6)
    morning_session_start_time = models.TimeField(default="08:30:00")
    morning_session_interval = models.PositiveIntegerField(default=60) # minutes (fallback)
    morning_session_durations = models.TextField(default="60,60,60,60,60,60") # comma-separated
    morning_break_after_slot = models.PositiveIntegerField(default=3)
    morning_break_duration = models.PositiveIntegerField(default=15) # minutes
    morning_policy = models.CharField(
        max_length=20, 
        default='TWO_COURSES', 
        choices=(('ONE_COURSE', 'One Course Per Day'), ('TWO_COURSES', 'Two Courses Per Day'))
    )
    
    # Afternoon Shift Configuration
    afternoon_session_slots = models.PositiveIntegerField(default=4)
    afternoon_session_start_time = models.TimeField(default="14:00:00")
    afternoon_session_interval = models.PositiveIntegerField(default=60) # minutes (fallback)
    afternoon_session_durations = models.TextField(default="60,60,60,60") # comma-separated
    afternoon_break_after_slot = models.PositiveIntegerField(default=2)
    afternoon_break_duration = models.PositiveIntegerField(default=15) # minutes
    afternoon_policy = models.CharField(
        max_length=20, 
        default='TWO_COURSES', 
        choices=(('ONE_COURSE', 'One Course Per Day'), ('TWO_COURSES', 'Two Courses Per Day'))
    )
    
    # Fresh Shift Configuration
    fresh_session_slots = models.PositiveIntegerField(default=4)
    fresh_session_start_time = models.TimeField(default="18:30:00")
    fresh_session_interval = models.PositiveIntegerField(default=60) # minutes (fallback)
    fresh_session_durations = models.TextField(default="60,60,60,60") # comma-separated
    fresh_break_after_slot = models.PositiveIntegerField(default=2)
    fresh_break_duration = models.PositiveIntegerField(default=15) # minutes
    fresh_policy = models.CharField(
        max_length=20, 
        default='TWO_COURSES', 
        choices=(('ONE_COURSE', 'One Course Per Day'), ('TWO_COURSES', 'Two Courses Per Day'))
    )
    
    # Staff Attendance Configuration
    staff_attendance_start_buffer = models.PositiveIntegerField(default=5, help_text="Minutes before first session when attendance opens")
    staff_attendance_normal_end = models.PositiveIntegerField(default=30, help_text="Minutes after first session when normal attendance ends")
    staff_attendance_late_end = models.PositiveIntegerField(default=120, help_text="Minutes after first session when late attendance ends")
    
    def get_work_days_list(self):
        return self.work_days.split(',') if self.work_days else []

    academic_year_start = models.DateField(null=True, blank=True)
    academic_year_status = models.CharField(
        max_length=10, 
        choices=(('OPEN', 'Open'), ('ENDED', 'Ended')), 
        default='OPEN'
    )
    current_semester = models.CharField(
        max_length=50, 
        choices=(
            ('FIRST', 'First Semester'), 
            ('SECOND', 'Second Semester'), 
            ('SUMMER', 'Summer Semester')
        ),
        default='FIRST'
    )
    is_holiday = models.BooleanField(default=False)
    
    # Advanced Semester Management
    semesters_per_year = models.PositiveSmallIntegerField(default=2)
    semester_start_date = models.DateField(null=True, blank=True)
    semester_duration_months = models.PositiveSmallIntegerField(default=4)
    
    mid_exam_start = models.DateField(null=True, blank=True)
    mid_exam_end = models.DateField(null=True, blank=True)
    final_exam_start = models.DateField(null=True, blank=True)
    final_exam_end = models.DateField(null=True, blank=True)
    
    # Shift Selection System
    enable_shift_selection = models.BooleanField(default=False, help_text="Enable shift selection during holiday period")
    require_shift_reason = models.BooleanField(default=False, help_text="Make shift selection reason mandatory")
    require_work_document = models.BooleanField(default=False, help_text="Require work document for afternoon shift")
    morning_shift_limit = models.PositiveIntegerField(null=True, blank=True, help_text="Maximum students for morning shift (optional)")
    afternoon_shift_limit = models.PositiveIntegerField(null=True, blank=True, help_text="Maximum students for afternoon shift (optional)")
    auto_approve_shifts = models.BooleanField(default=False, help_text="Automatically approve shift requests")
    
    class Meta:
        verbose_name = "System Configuration"
        verbose_name_plural = "System Configuration"

class Semester(models.Model):
    name = models.CharField(max_length=100)
    academic_year = models.CharField(max_length=50) # e.g. "2025-2026"
    start_date = models.DateField()
    duration_months = models.PositiveSmallIntegerField(default=4)
    
    mid_exam_start = models.DateField(null=True, blank=True)
    mid_exam_end = models.DateField(null=True, blank=True)
    final_exam_start = models.DateField(null=True, blank=True)
    final_exam_end = models.DateField(null=True, blank=True)
    
    is_current = models.BooleanField(default=False)
    end_date = models.DateField(null=True, blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.name} ({self.academic_year})"
        
    def save(self, *args, **kwargs):
        if self.is_current:
            # Ensure only one semester is current
            Semester.objects.filter(is_current=True).exclude(id=self.id).update(is_current=False)
        super().save(*args, **kwargs)

class SemesterLevel(models.Model):
    """Track which levels are active in each semester with special handling for Freshman"""
    semester = models.ForeignKey(Semester, on_delete=models.CASCADE, related_name='semester_levels')
    level = models.ForeignKey(Level, on_delete=models.CASCADE, related_name='semester_levels')
    is_active = models.BooleanField(default=True)
    
    # Special fields for Freshman level
    custom_start_date = models.DateField(null=True, blank=True, 
                                          help_text="Custom start date for Freshman level. If null, uses semester start date.")
    custom_end_date = models.DateField(null=True, blank=True,
                                        help_text="Custom end date for Freshman level. If null, uses semester end date.")
    added_date = models.DateTimeField(auto_now_add=True,
                                      help_text="When this level was added to the semester")
    
    class Meta:
        unique_together = ('semester', 'level')
        
    def __str__(self):
        return f"{self.level.name} in {self.semester.name}"
    
    @property
    def effective_start_date(self):
        """Get the actual start date for this level in this semester"""
        if self.level.name.lower() == 'freshman' and self.custom_start_date:
            return self.custom_start_date
        return self.semester.start_date
    
    @property
    def effective_end_date(self):
        """Get the actual end date for this level in this semester"""
        if self.level.name.lower() == 'freshman' and self.custom_end_date:
            return self.custom_end_date
        return self.semester.end_date

class Course(models.Model):
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=20)
    department = models.ForeignKey(Department, on_delete=models.CASCADE, related_name='courses')
    level = models.ForeignKey(Level, on_delete=models.CASCADE, related_name='courses')
    semester = models.ForeignKey(Semester, on_delete=models.CASCADE, related_name='courses', null=True, blank=True)

    class Meta:
        unique_together = ('code', 'semester')

    def __str__(self):
        return f"{self.name} ({self.code})"

class DailySession(models.Model):
    DAY_CHOICES = (
        ('SAT', 'Saturday'),
        ('SUN', 'Sunday'),
        ('MON', 'Monday'),
        ('TUE', 'Tuesday'),
        ('WED', 'Wednesday'),
        ('THU', 'Thursday'),
        ('FRI', 'Friday'),
    )
    day_of_week = models.CharField(max_length=3, choices=DAY_CHOICES)
    start_time = models.TimeField()
    end_time = models.TimeField()
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='daily_sessions')
    teacher = models.ForeignKey(User, on_delete=models.CASCADE, limit_choices_to={'role': 'TEACHER'}, related_name='teaching_sessions')
    classroom = models.ForeignKey(Classroom, on_delete=models.CASCADE, related_name='daily_sessions')
    session_number = models.PositiveIntegerField(default=1)

    def __str__(self):
        return f"{self.get_day_of_week_display()} {self.start_time}-{self.end_time}: {self.course.name}"

class ExamSession(models.Model):
    EXAM_TYPE_CHOICES = (
        ('MID', 'Mid-Term Exam'),
        ('FINAL', 'Final Exam'),
    )
    date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='exam_sessions')
    classroom = models.ForeignKey(Classroom, on_delete=models.CASCADE, related_name='exam_sessions')
    semester = models.ForeignKey(Semester, on_delete=models.CASCADE, related_name='exam_sessions')
    exam_type = models.CharField(max_length=5, choices=EXAM_TYPE_CHOICES)

    def __str__(self):
        return f"{self.get_exam_type_display()} - {self.course.name} ({self.date})"

class AttendanceSession(models.Model):
    """Tracks whether attendance was taken for a specific session on a specific date."""
    daily_session = models.ForeignKey(DailySession, on_delete=models.CASCADE, related_name='attendance_sessions')
    date = models.DateField()
    teacher = models.ForeignKey(User, on_delete=models.CASCADE, limit_choices_to={'role': 'TEACHER'}, related_name='attendance_sessions')
    is_submitted = models.BooleanField(default=False)
    is_locked = models.BooleanField(default=False)
    submitted_at = models.DateTimeField(null=True, blank=True)
    unlocked_at = models.DateTimeField(null=True, blank=True)
    allow_teacher_late = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('daily_session', 'date')

    def __str__(self):
        return f"Attendance: {self.daily_session.course.name} on {self.date}"

class AttendanceRecord(models.Model):
    """Individual student attendance for a specific session on a specific date."""
    STATUS_CHOICES = (
        ('P', 'Present'),
        ('A', 'Absent'),
        ('L', 'Late'),
    )
    attendance_session = models.ForeignKey(AttendanceSession, on_delete=models.CASCADE, related_name='records')
    student = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='attendance_records')
    status = models.CharField(max_length=1, choices=STATUS_CHOICES, default='P')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('attendance_session', 'student')

    def __str__(self):
        return f"{self.student.user.get_full_name()} - {self.get_status_display()} on {self.attendance_session.date}"

class AttendanceUnlockRequest(models.Model):
    STATUS_CHOICES = (
        ('PENDING', 'Pending'),
        ('APPROVED', 'Approved'),
        ('REJECTED', 'Rejected'),
    )
    daily_session = models.ForeignKey('DailySession', on_delete=models.CASCADE, related_name='unlock_requests')
    date = models.DateField()
    teacher = models.ForeignKey(User, on_delete=models.CASCADE, related_name='unlock_requests')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        unique_together = ('daily_session', 'date')
        ordering = ['-created_at']
        
    def __str__(self):
        return f"Unlock Request from {self.teacher.get_full_name()} for S{self.daily_session.session_number} on {self.date}"

class StaffAttendanceRecord(models.Model):
    STATUS_CHOICES = (
        ('PRESENT', 'Present'),
        ('LATE', 'Late'),
        ('OUT_OF_RANGE', 'Out of Range'),
    )
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='staff_attendance')
    timestamp = models.DateTimeField(auto_now_add=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    distance = models.FloatField(help_text="Distance from campus in meters")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PRESENT')

    class Meta:
        ordering = ['-timestamp']

    def __str__(self):
        return f"{self.user.get_full_name()} - {self.timestamp} ({self.status})"

class AssessmentSegment(models.Model):
    TYPE_CHOICES = (
        ('QUIZ', 'Quiz'),
        ('ASSIGNMENT', 'Assignment'),
        ('MID_EXAM', 'Mid-Term Exam'),
        ('FINAL_EXAM', 'Final Exam'),
    )
    name = models.CharField(max_length=100)
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='assessments')
    classroom = models.ForeignKey(Classroom, on_delete=models.CASCADE, related_name='assessments', null=True, blank=True)
    teacher = models.ForeignKey(User, on_delete=models.CASCADE, limit_choices_to={'role': 'TEACHER'})
    type = models.CharField(max_length=20, choices=TYPE_CHOICES, default='ASSIGNMENT')
    max_marks = models.DecimalField(max_digits=5, decimal_places=2)
    description = models.TextField(null=True, blank=True, help_text="Visible to students and Dean")
    due_date = models.DateTimeField(null=True, blank=True)
    is_group = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} - {self.course.name}"

class AssessmentSubmission(models.Model):
    STATUS_CHOICES = (
        ('PENDING', 'Pending'),
        ('APPROVED', 'Approved'),
        ('REJECTED', 'Rejected'),
    )
    assessment = models.ForeignKey(AssessmentSegment, on_delete=models.CASCADE, related_name='submissions')
    student = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='submissions') # The one who submitted
    group_members = models.ManyToManyField(StudentProfile, related_name='group_submissions', blank=True)
    file = models.FileField(upload_to='submissions/', null=True, blank=True)
    text_content = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')
    rejection_comment = models.TextField(null=True, blank=True)
    submitted_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Submission for {self.assessment.name} by {self.student.user.username}"

class SubmissionFile(models.Model):
    submission = models.ForeignKey(AssessmentSubmission, on_delete=models.CASCADE, related_name='files')
    file = models.FileField(upload_to='submissions/')
    original_name = models.CharField(max_length=255)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.original_name} ({self.submission.student.user.username})"

class Grade(models.Model):
    assessment = models.ForeignKey(AssessmentSegment, on_delete=models.CASCADE, related_name='grades')
    student = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='grades')
    score = models.DecimalField(max_digits=5, decimal_places=2)
    feedback = models.TextField(blank=True, null=True)
    graded_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('assessment', 'student')

    def __str__(self):
        return f"{self.student.user.get_full_name()} - {self.assessment.name}: {self.score}"

class CourseOutline(models.Model):
    course = models.OneToOneField(Course, on_delete=models.CASCADE, related_name='outline')
    description = models.TextField(blank=True, null=True, help_text="General overview of the course.")
    objectives = models.TextField(blank=True, null=True, help_text="What students will learn.")
    materials = models.TextField(blank=True, null=True, help_text="Books, tools, or links.")
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Outline for {self.course.name}"

class CourseDocument(models.Model):
    outline = models.ForeignKey(CourseOutline, on_delete=models.CASCADE, related_name='documents')
    file = models.FileField(upload_to='course_docs/')
    title = models.CharField(max_length=255, blank=True, null=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.title or self.file.name}"

class AssistantDeanPermission(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='assistant_dean_permissions')
    
    # Granular Permissions
    # User & Staff Management
    can_manage_users = models.BooleanField(default=False)
    can_manage_staff = models.BooleanField(default=False)
    can_reset_password = models.BooleanField(default=False)
    
    # Students & Graduates
    can_manage_levels = models.BooleanField(default=False)
    can_manage_classes = models.BooleanField(default=False)
    can_manage_students = models.BooleanField(default=False)
    can_manage_analytics = models.BooleanField(default=False)
    can_manage_graduates = models.BooleanField(default=False)
    can_manage_assessments = models.BooleanField(default=False)
    
    # Academic Operations
    can_manage_academic_config = models.BooleanField(default=False)
    can_manage_courses = models.BooleanField(default=False)
    can_manage_timetable = models.BooleanField(default=False)
    can_manage_exams = models.BooleanField(default=False)
    
    # Attendance
    can_manage_attendance = models.BooleanField(default=False)
    can_unlock_attendance = models.BooleanField(default=False)
    
    # System
    can_send_notifications = models.BooleanField(default=False)
    

    def __str__(self):
        return f"Permissions for {self.user.username}"


class ShiftRequest(models.Model):
    """Model for student shift selection requests during holiday period"""
    
    SHIFT_CHOICES = (
        ('MORNING', 'Morning Shift'),
        ('AFTERNOON', 'Afternoon Shift'),
    )
    
    STATUS_CHOICES = (
        ('PENDING', 'Pending'),
        ('APPROVED', 'Approved'),
        ('REJECTED', 'Rejected'),
    )
    
    REASON_CHOICES = (
        ('WORK', 'I am working'),
        ('FAMILY', 'Family commitments'),
        ('TRANSPORT', 'Transportation issues'),
        ('PREFERENCE', 'Personal preference'),
        ('OVERFLOW', 'Requested shift was full'),
        ('OTHER', 'Other reason'),
    )
    
    student = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='shift_requests')
    requested_shift = models.CharField(max_length=10, choices=SHIFT_CHOICES)
    reason = models.CharField(max_length=20, choices=REASON_CHOICES)
    reason_detail = models.TextField(blank=True, help_text="Detailed explanation for shift request")
    work_document = models.FileField(
        upload_to='shift_documents/', 
        null=True, 
        blank=True, 
        help_text="Document verification for work (if applicable)"
    )
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='PENDING')
    approved_by = models.ForeignKey(
        User, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True, 
        limit_choices_to={'role__in': ['DEAN', 'ASSISTANT_DEAN']},
        related_name='approved_shift_requests'
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True, help_text="Reason for rejection")
    is_priority = models.BooleanField(default=False, help_text="Mark as high priority request")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['-created_at']
        unique_together = ['student', 'requested_shift']
    
    def __str__(self):
        return f"{self.student.user.username} - {self.get_requested_shift_display()} ({self.get_status_display})"
    
    def can_approve(self):
        """Check if this request can be approved based on capacity limits"""
        if not self.status == 'PENDING':
            return False
            
        from .models import SystemConfiguration
        config = SystemConfiguration.objects.first()
        if not config:
            return True
            
        # Count current approved requests for this shift
        current_count = ShiftRequest.objects.filter(
            requested_shift=self.requested_shift,
            status='APPROVED'
        ).count()
        
        # Check limits
        if self.requested_shift == 'MORNING' and config.morning_shift_limit:
            return current_count < config.morning_shift_limit
        elif self.requested_shift == 'AFTERNOON' and config.afternoon_shift_limit:
            return current_count < config.afternoon_shift_limit
            
        return True
