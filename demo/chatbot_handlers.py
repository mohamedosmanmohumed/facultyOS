from django.db.models import Q, Count, Avg
from django.utils import timezone
from django.apps import apps
from .models import (
    User,
    StudentProfile,
    Department,
    Classroom,
    Grade,
    AttendanceRecord,
    DailySession,
    Semester,
    Course,
    ExamSession,
    AttendanceSession,
    AssessmentSegment,
)
import json
import re


READABLE_MODELS = {
    "users": "User",
    "user": "User",
    "students": "StudentProfile",
    "student": "StudentProfile",
    "teachers": "User",
    "teacher": "User",
    "departments": "Department",
    "department": "Department",
    "classrooms": "Classroom",
    "classroom": "Classroom",
    "courses": "Course",
    "course": "Course",
    "semesters": "Semester",
    "semester": "Semester",
    "sessions": "DailySession",
    "daily sessions": "DailySession",
    "exam sessions": "ExamSession",
    "exams": "ExamSession",
    "attendance sessions": "AttendanceSession",
    "attendance records": "AttendanceRecord",
    "attendance": "AttendanceRecord",
    "assessments": "AssessmentSegment",
    "assessment segments": "AssessmentSegment",
    "grades": "Grade",
}


def get_conversational_reply(user_message: str, user_role: str):
    """
    Human-like fallback when no strict DB intent is matched.
    Keeps the assistant conversational while staying database-grounded.
    """
    msg = (user_message or "").strip()
    lowered = msg.lower()

    greeting_tokens = {"hi", "hello", "hey", "good morning", "good afternoon", "good evening", "salam", "yo"}
    if any(token in lowered for token in greeting_tokens):
        role_line = "dean dashboard and operations" if user_role in {"DEAN", "ASSISTANCE_DEAN"} else "your academic system data"
        return (
            "Hey! I am here with you.\n\n"
            f"I can think through questions about **{role_line}** and answer from your saved FacultyOS data.\n"
            "Try asking naturally, for example:\n"
            "- \"How many teachers do we have right now?\"\n"
            "- \"Show me all teacher names\"\n"
            "- \"Give me a quick system summary\"\n"
            "- \"Show student report for ST1234\""
        )

    if any(k in lowered for k in ["who are you", "what are you", "are you ai", "brain"]):
        return (
            "I am your FacultyOS AI assistant.\n\n"
            "I do not just chat; I read your saved system data and answer based on real records "
            "(students, teachers, attendance, exams, courses, and more). "
            "Ask me in normal language and I will figure it out."
        )

    return (
        "I understand. Ask me your question in plain language, and I will answer from your saved FacultyOS data.\n\n"
        "If you want, start with:\n"
        "- \"Give me a full system summary\"\n"
        "- \"List all teachers\"\n"
        "- \"Show database schema\""
    )


def _resolve_model_from_text(text: str):
    lowered = (text or "").lower()
    for token, model_name in READABLE_MODELS.items():
        if token in lowered:
            model = apps.get_model("demo", model_name)
            if model_name == "User" and ("teacher" in lowered or "teachers" in lowered):
                return model, {"role": "TEACHER"}, model_name
            return model, {}, model_name
    return None, {}, None


def get_database_schema_snapshot():
    """Returns a concise schema snapshot for core FacultyOS models."""
    core_models = [
        "User", "Department", "Classroom", "StudentProfile", "Course", "Semester",
        "DailySession", "ExamSession", "AttendanceSession", "AttendanceRecord",
        "AssessmentSegment", "Grade"
    ]
    output = []
    for model_name in core_models:
        model = apps.get_model("demo", model_name)
        fields = []
        for f in model._meta.fields:
            fields.append({
                "name": f.name,
                "type": f.get_internal_type()
            })
        output.append({
            "model": model_name,
            "table": model._meta.db_table,
            "fields": fields
        })
    return output


def get_model_record_count(model_name: str):
    """Returns row count for a given model name (demo app)."""
    model = apps.get_model("demo", model_name)
    return {"model": model_name, "count": model.objects.count()}


def list_model_records(model_name: str, limit: int = 10):
    """Returns sample rows for a given model with safe field values."""
    model = apps.get_model("demo", model_name)
    limit = max(1, min(int(limit), 50))
    rows = []
    qs = model.objects.all()[:limit]
    for obj in qs:
        row = {"id": getattr(obj, "id", None), "display": str(obj)}
        for f in model._meta.fields:
            if f.name in {"password", "verification_code"}:
                continue
            value = getattr(obj, f.name, None)
            if hasattr(value, "isoformat"):
                value = value.isoformat()
            row[f.name] = value
        rows.append(row)
    return {"model": model_name, "rows": rows}


def search_students(query: str):
    """
    Searches for students by name, username, or student ID.
    Returns a list of matching student summaries.
    """
    students = StudentProfile.objects.filter(
        Q(student_id__icontains=query) |
        Q(user__first_name__icontains=query) |
        Q(user__last_name__icontains=query) |
        Q(user__username__icontains=query)
    ).select_related('user', 'classroom', 'classroom__level', 'department')[:5]
    
    if not students:
        return "No students found matching your query."
    
    results = []
    for s in students:
        results.append({
            "full_name": s.user.get_full_name() or s.user.username,
            "student_id": s.student_id,
            "classroom": s.classroom.name if s.classroom else "N/A",
            "level": s.classroom.level.name if s.classroom and s.classroom.level else "N/A",
            "department": s.department.name if s.department else "N/A",
            "role": "STUDENT"
        })
    return results

def get_student_academic_report(student_id: str):
    """
    Fetches detailed academic and attendance report for a specific student ID.
    Includes GPA (approx), attendance rate, and recent grades.
    """
    try:
        student = StudentProfile.objects.select_related('user', 'classroom', 'department').get(student_id=student_id)
        stats = student.get_academic_stats()
        att = student.get_attendance_stats()
        status = student.get_overall_status()
        
        # Calculate summary metrics
        total_earned = sum(c['total_earned'] for c in stats)
        total_max = sum(c['total_max'] for c in stats)
        avg_percentage = round((total_earned / total_max) * 100, 1) if total_max > 0 else 0
        
        present_count = sum(1 for h in att['history'] if h['status'] == 'P') if att else 0
        total_count = len(att['history']) if att else 0
        att_rate = round((present_count / total_count) * 100, 1) if total_count > 0 else 0
        
        return {
            "name": student.user.get_full_name(),
            "status": status['label'],
            "standing": status['desc'],
            "overall_grade": f"{avg_percentage}%",
            "attendance_rate": f"{att_rate}%",
            "classroom": student.classroom.name,
            "department": student.department.name,
            "recent_grades": [
                {
                    "course": g.assessment.course.name,
                    "score": f"{g.score}/{g.assessment.max_marks}",
                    "type": g.assessment.get_type_display()
                } for g in Grade.objects.filter(student=student).order_by('-graded_at')[:5]
            ]
        }
    except StudentProfile.DoesNotExist:
        return f"Error: Student with ID {student_id} not found."

def search_teachers(query: str):
    """Searches for teachers by name or username. Returns their assigned courses."""
    teachers = User.objects.filter(
        Q(role='TEACHER') & (
            Q(first_name__icontains=query) |
            Q(last_name__icontains=query) |
            Q(username__icontains=query)
        )
    )[:5]
    
    if not teachers:
        return "No teachers found matching your query."
    
    results = []
    for t in teachers:
        courses = Course.objects.filter(dailysession__teacher=t).distinct()
        results.append({
            "name": t.get_full_name() or t.username,
            "username": t.username,
            "email": t.email,
            "courses": [c.name for c in courses]
        })
    return results


def list_teacher_names(limit: int = 100):
    """Returns teacher names/usernames for dean/admin list requests."""
    teachers = User.objects.filter(role='TEACHER').order_by('first_name', 'last_name', 'username')[:limit]
    return [
        {
            "name": t.get_full_name().strip() or t.username,
            "username": t.username
        }
        for t in teachers
    ]

def get_system_wide_stats():
    """Provides high-level system statistics for the Dean."""
    return {
        "total_students": StudentProfile.objects.count(),
        "total_teachers": User.objects.filter(role='TEACHER').count(),
        "total_departments": Department.objects.count(),
        "total_classrooms": Classroom.objects.count(),
        "active_semester": Semester.objects.filter(is_current=True).first().name if Semester.objects.filter(is_current=True).exists() else "None"
    }

def get_classroom_schedule(classroom_name: str):
    """Fetches the weekly schedule for a specific classroom."""
    classroom = Classroom.objects.filter(name__icontains=classroom_name).first()
    if not classroom:
        return f"Classroom '{classroom_name}' not found."
    
    sessions = DailySession.objects.filter(classroom=classroom).select_related('course', 'teacher').order_by('day_of_week', 'session_number')
    schedule = {}
    for s in sessions:
        day = s.get_day_of_week_display()
        if day not in schedule:
            schedule[day] = []
        schedule[day].append({
            "time": f"{s.start_time.strftime('%H:%M')} - {s.end_time.strftime('%H:%M')}",
            "course": s.course.name,
            "teacher": s.teacher.get_full_name() or s.teacher.username,
            "session": s.session_number
        })
    return {
        "classroom": classroom.name,
        "shift": classroom.get_shift_display(),
        "weekly_schedule": schedule
    }


def get_dean_operational_summary():
    """Returns a concise operations snapshot for dean-level questions."""
    today = timezone.localdate()
    current_sem = Semester.objects.filter(is_current=True).first()

    upcoming_exams_qs = ExamSession.objects.filter(date__gte=today)
    if current_sem:
        upcoming_exams_qs = upcoming_exams_qs.filter(semester=current_sem)

    attendance_today = AttendanceSession.objects.filter(date=today)
    submitted_today = attendance_today.filter(is_submitted=True).count()
    total_today = attendance_today.count()
    attendance_completion = round((submitted_today / total_today) * 100, 1) if total_today else 0

    return {
        "date": str(today),
        "active_semester": current_sem.name if current_sem else "None",
        "totals": {
            "students": StudentProfile.objects.count(),
            "teachers": User.objects.filter(role='TEACHER').count(),
            "departments": Department.objects.count(),
            "classrooms": Classroom.objects.count(),
            "courses": Course.objects.count(),
        },
        "upcoming_exams": {
            "total": upcoming_exams_qs.count(),
            "mid": upcoming_exams_qs.filter(exam_type='MID').count(),
            "final": upcoming_exams_qs.filter(exam_type='FINAL').count(),
        },
        "attendance_today": {
            "submitted_sessions": submitted_today,
            "total_sessions": total_today,
            "completion_percent": attendance_completion,
        },
        "assessments": {
            "total": AssessmentSegment.objects.count(),
            "quiz": AssessmentSegment.objects.filter(type='QUIZ').count(),
            "assignment": AssessmentSegment.objects.filter(type='ASSIGNMENT').count(),
            "mid_exam": AssessmentSegment.objects.filter(type='MID_EXAM').count(),
            "final_exam": AssessmentSegment.objects.filter(type='FINAL_EXAM').count(),
        }
    }


def answer_from_saved_data(user_message: str, user_role: str):
    """
    Deterministic fallback that answers common FacultyOS questions directly from DB.
    Returns markdown string or None if no confident match.
    """
    msg = (user_message or "").strip()
    if not msg:
        return None
    lowered = msg.lower()

    # Database-wide schema/structure questions
    if any(k in lowered for k in ["database schema", "db schema", "tables", "models in database", "database structure"]):
        schema = get_database_schema_snapshot()
        lines = ["### FacultyOS Database Schema Snapshot"]
        for item in schema:
            fields = ", ".join(f"{f['name']} ({f['type']})" for f in item["fields"][:8])
            if len(item["fields"]) > 8:
                fields += ", ..."
            lines.append(f"- **{item['model']}** (`{item['table']}`): {fields}")
        return "\n".join(lines)

    # Generic model count/list questions
    has_data_intent = any(k in lowered for k in ["database", "db", "table", "model", "records", "rows", "data"])
    asks_count = any(k in lowered for k in ["how many", "count", "total"])
    asks_list = any(k in lowered for k in ["list", "show", "display", "sample", "preview"])
    model, base_filter, model_name = _resolve_model_from_text(lowered)
    if model and (has_data_intent or asks_count or asks_list):
        if asks_count:
            count = model.objects.filter(**base_filter).count()
            label = "teachers" if base_filter.get("role") == "TEACHER" else model_name
            return f"### Database Count\n- **{label}:** {count}"

        qs = model.objects.filter(**base_filter)
        rows = qs[:15]
        if not rows:
            return f"No records found for {model_name}."
        lines = [f"### Sample Records: {model_name}"]
        for obj in rows:
            lines.append(f"- {str(obj)}")
        return "\n".join(lines)

    # Dean / admin broad summary questions
    dean_summary_triggers = [
        "overview", "summary", "system status", "dashboard", "how is the system",
        "stats", "statistics", "report", "what is happening"
    ]
    if user_role in {"DEAN", "ASSISTANCE_DEAN"} and any(t in lowered for t in dean_summary_triggers):
        data = get_dean_operational_summary()
        return (
            "### FacultyOS Operational Summary\n"
            f"- **Date:** {data['date']}\n"
            f"- **Active Semester:** {data['active_semester']}\n"
            f"- **Students:** {data['totals']['students']}\n"
            f"- **Teachers:** {data['totals']['teachers']}\n"
            f"- **Departments:** {data['totals']['departments']}\n"
            f"- **Classrooms:** {data['totals']['classrooms']}\n"
            f"- **Courses:** {data['totals']['courses']}\n\n"
            "### Upcoming Exams\n"
            f"- **Total:** {data['upcoming_exams']['total']}\n"
            f"- **Mid-Term:** {data['upcoming_exams']['mid']}\n"
            f"- **Final:** {data['upcoming_exams']['final']}\n\n"
            "### Attendance Today\n"
            f"- **Submitted Sessions:** {data['attendance_today']['submitted_sessions']}/{data['attendance_today']['total_sessions']}\n"
            f"- **Completion:** {data['attendance_today']['completion_percent']}%\n"
        )

    # Student report by ID in prompt
    student_id_match = re.search(r"\b([A-Za-z]{0,4}\d{3,})\b", msg)
    if "student" in lowered and ("report" in lowered or "attendance" in lowered or "grade" in lowered or "status" in lowered):
        if student_id_match:
            report = get_student_academic_report(student_id_match.group(1))
            if isinstance(report, str):
                return report
            grade_rows = "\n".join(
                f"- {r['course']} ({r['type']}): **{r['score']}**"
                for r in report["recent_grades"]
            ) or "- No grades recorded yet."
            return (
                f"### Student Report: {report['name']}\n"
                f"- **Classroom:** {report['classroom']}\n"
                f"- **Department:** {report['department']}\n"
                f"- **Academic Status:** {report['status']}\n"
                f"- **Standing:** {report['standing']}\n"
                f"- **Overall Grade:** {report['overall_grade']}\n"
                f"- **Attendance Rate:** {report['attendance_rate']}\n\n"
                "### Recent Grades\n"
                f"{grade_rows}"
            )

    # Student search by free text
    if "student" in lowered and any(k in lowered for k in ["find", "search", "lookup", "show", "list"]):
        query = msg
        for token in ["find", "search", "lookup", "show", "list", "student", "students", "for", "about"]:
            query = re.sub(rf"\b{token}\b", "", query, flags=re.IGNORECASE)
        query = query.strip() or msg
        result = search_students(query)
        if isinstance(result, str):
            return result
        lines = []
        for s in result:
            lines.append(
                f"- **{s['full_name']}** ({s['student_id']}) - {s['classroom']} / {s['level']} - {s['department']}"
            )
        return "### Matching Students\n" + "\n".join(lines)

    # Teacher names list
    teacher_list_triggers = [
        "teacher names",
        "teachers names",
        "list teachers",
        "show teachers",
        "tell me the teacher names",
        "tell me teacher names",
        "all teachers",
    ]
    if any(k in lowered for k in teacher_list_triggers):
        teachers = list_teacher_names()
        if not teachers:
            return "No teachers found in the system."
        lines = [f"- **{t['name']}** (`{t['username']}`)" for t in teachers]
        return "### Teachers in System\n" + "\n".join(lines)

    # Teacher search
    if "teacher" in lowered and any(k in lowered for k in ["find", "search", "lookup", "show", "list", "who teaches"]):
        query = msg
        for token in ["find", "search", "lookup", "show", "list", "teacher", "teachers", "for", "about", "who teaches"]:
            query = re.sub(rf"\b{token}\b", "", query, flags=re.IGNORECASE)
        query = query.strip() or msg
        result = search_teachers(query)
        if isinstance(result, str):
            return result
        lines = []
        for t in result:
            courses = ", ".join(t["courses"]) if t["courses"] else "No courses assigned"
            lines.append(f"- **{t['name']}** (`{t['username']}`) — {courses}")
        return "### Matching Teachers\n" + "\n".join(lines)

    # Classroom schedule lookup
    if "schedule" in lowered and ("classroom" in lowered or "class" in lowered):
        classrooms = Classroom.objects.all().values_list("name", flat=True)
        matched_name = None
        for cname in classrooms:
            if cname.lower() in lowered:
                matched_name = cname
                break
        if matched_name:
            schedule = get_classroom_schedule(matched_name)
            if isinstance(schedule, str):
                return schedule
            lines = [f"### Weekly Schedule: {schedule['classroom']} ({schedule['shift']} Shift)"]
            for day, sessions in schedule["weekly_schedule"].items():
                lines.append(f"**{day}**")
                for s in sessions:
                    lines.append(f"- Session {s['session']}: {s['course']} ({s['time']}) - {s['teacher']}")
            return "\n".join(lines)

    # System stats quick answers
    stats_triggers = [
        "how many students",
        "how many teachers",
        "how many classrooms",
        "how many departments",
        "total students",
        "total teachers",
        "total classrooms",
        "total departments",
        "active semester",
        "teachers are in the system",
        "students are in the system",
        "classrooms are in the system",
        "departments are in the system",
    ]
    if any(k in lowered for k in stats_triggers):
        stats = get_system_wide_stats()
        return (
            "### System Statistics\n"
            f"- **Total Students:** {stats['total_students']}\n"
            f"- **Total Teachers:** {stats['total_teachers']}\n"
            f"- **Total Departments:** {stats['total_departments']}\n"
            f"- **Total Classrooms:** {stats['total_classrooms']}\n"
            f"- **Active Semester:** {stats['active_semester']}"
        )

    # Last-resort DB overview when user asks broad DB questions
    if any(k in lowered for k in ["my database", "about database", "everything about database", "all data"]):
        stats = get_system_wide_stats()
        return (
            "### Database Overview\n"
            f"- **Students:** {stats['total_students']}\n"
            f"- **Teachers:** {stats['total_teachers']}\n"
            f"- **Departments:** {stats['total_departments']}\n"
            f"- **Classrooms:** {stats['total_classrooms']}\n"
            f"- **Active Semester:** {stats['active_semester']}\n\n"
            "Ask me for specific data like:\n"
            "- `count teachers`\n"
            "- `list students`\n"
            "- `show courses`\n"
            "- `database schema`"
        )

    return get_conversational_reply(msg, user_role)
