import os
import socket
from django.shortcuts import render, redirect
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from .models import User, Department, SystemConfiguration
from .utils import send_password_reset_email
import secrets
import string

def login_view(request):
    if request.user.is_authenticated:
        return redirect('dashboard')
    
    if request.method == 'POST':
        u = request.POST.get('username').strip()
        p = request.POST.get('password')
        
        # Try authenticating with username
        user = authenticate(username=u, password=p)
        
        # Fallback: Try authenticating with email if u looks like an email
        if not user and '@' in u:
            temp_user = User.objects.filter(email=u).first()
            if temp_user:
                user = authenticate(username=temp_user.username, password=p)

        if user:
            login(request, user)
            if user.must_change_password and user.role != 'DEVELOPER':
                return redirect('change_password')
            messages.success(request, f"Welcome back, {user.first_name or user.username}!")
            
            # Use 'next' parameter if available, else fallback to dashboard
            next_url = request.GET.get('next')
            if next_url and next_url.startswith('/'):
                return redirect(next_url)
                
            return redirect('dashboard')
        else:
            messages.error(request, "Invalid username or password.")
    
    return render(request, 'demo/login.html', {'hide_sidebar': True})

def logout_view(request):
    logout(request)
    messages.info(request, "Logged out successfully.")
    return redirect('login')

@login_required
def dashboard(request):
    config = SystemConfiguration.objects.first()
    
    # Holiday / Ended Year Check for Teachers and Students
    if config and (config.is_holiday or config.academic_year_status == 'ENDED'):
        if request.user.role in ['TEACHER', 'STUDENT']:
            return redirect('holiday_page')

    if request.user.role == 'DEVELOPER':
        return redirect('developer_dashboard')
    if request.user.role in ['DEAN', 'ASSISTANCE_DEAN']:
        return redirect('dean_dashboard')
    if request.user.role == 'TEACHER':
        return redirect('teacher_dashboard')
    if request.user.role == 'STUDENT':
        return redirect('student_dashboard')
    return render(request, 'demo/dashboard.html')

@login_required
def holiday_page(request):
    config = SystemConfiguration.objects.first()
    # If not holiday, redirect back to dashboard
    if config and not config.is_holiday and config.academic_year_status == 'OPEN':
        return redirect('dashboard')
    return render(request, 'demo/holiday.html', {'sys_config': config})

@login_required
def developer_dashboard(request):
    if request.user.role != 'DEVELOPER':
        messages.error(request, "Access denied.")
        return redirect('dashboard')
    
    # Overview stats
    stats = {
        'users_count': User.objects.count(),
        'dept_count': Department.objects.count(),
        'date_joined': request.user.date_joined,
    }
    return render(request, 'demo/developer_dashboard.html', {'stats': stats})

@login_required
def dev_users(request):
    if request.user.role != 'DEVELOPER':
        return redirect('dashboard')
    
    if request.method == 'POST':
        username = request.POST.get('username').strip()
        role = request.POST.get('role')
        # Auto-generated password: username + 123
        password = f"{username}123"
        if User.objects.filter(username=username).exists():
            messages.error(request, "Username already exists.")
        else:
            new_user = User.objects.create_user(username=username, password=password, role=role)
            new_user.must_change_password = True
            new_user.save()
            messages.success(request, f"User {username} created! Password is: {password}")
        return redirect('dev_users')

    users = User.objects.all().order_by('-date_joined')
    return render(request, 'demo/dev_users.html', {'users': users})

@login_required
def dev_config(request):
    if request.user.role != 'DEVELOPER':
        return redirect('dashboard')
    
    config, created = SystemConfiguration.objects.get_or_create(id=1)
    
    if request.method == 'POST':
        config.faculty_name = request.POST.get('faculty_name')
        config.university_name = request.POST.get('university_name')
        config.academic_year = request.POST.get('academic_year')
        config.latitude = request.POST.get('latitude')
        config.longitude = request.POST.get('longitude')
        
        if 'logo' in request.FILES:
            config.logo = request.FILES['logo']
        if 'university_logo' in request.FILES:
            config.university_logo = request.FILES['university_logo']
            
        config.smtp_email = request.POST.get('smtp_email')
        config.smtp_password = request.POST.get('smtp_password')
            
        config.save()
        messages.success(request, "Configuration updated successfully!")
        return redirect('dev_config')

    # Get local IP for QR code testing on same WiFi
    local_ip = "127.0.0.1"
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        s.close()
    except Exception:
        try:
            # Fallback for offline local networks
            local_ip = socket.gethostbyname(socket.gethostname())
        except Exception:
            pass

    return render(request, 'demo/dev_config.html', {
        'config': config,
        'local_ip': local_ip
    })

@login_required
def dev_departments(request):
    if request.user.role != 'DEVELOPER':
        return redirect('dashboard')
    
    if request.method == 'POST':
        name = request.POST.get('name')
        code = request.POST.get('code')
        Department.objects.create(name=name, code=code)
        messages.success(request, "Department added!")
        return redirect('dev_departments')

    departments = Department.objects.all()
    return render(request, 'demo/dev_departments.html', {'departments': departments})

@login_required
def change_password(request):
    if request.method == 'POST':
        p1 = request.POST.get('password')
        p2 = request.POST.get('confirm_password')
        
        if p1 != p2:
            messages.error(request, "Passwords do not match.")
        elif len(p1) < 6:
            messages.error(request, "Password must be at least 6 characters.")
        else:
            request.user.set_password(p1)
            request.user.must_change_password = False
            request.user.save()
            # Re-authenticate because set_password logs out the user in some versions/configs
            login(request, request.user)
            messages.success(request, "Password updated successfully!")
            return redirect('dashboard')
            
    return render(request, 'demo/change_password.html', {'hide_sidebar': True})

def forgot_password(request):
    if request.method == 'POST':
        email = request.POST.get('email').strip()
        user = User.objects.filter(email=email).first()
        
        if user:
            # Generate random 8-character password
            alphabet = string.ascii_letters + string.digits
            new_password = ''.join(secrets.choice(alphabet) for i in range(8))
            
            user.set_password(new_password)
            user.must_change_password = True
            user.save()
            
            # Send email
            success, message = send_password_reset_email(user, new_password)
            if success:
                messages.success(request, f"A new password has been sent to {email}. Please check your inbox.")
                return redirect('login')
            else:
                messages.error(request, f"Failed to send email: {message}")
        else:
            messages.error(request, "No account found with this email address.")
            
    return render(request, 'demo/forgot_password.html', {'hide_sidebar': True})

from django.views.decorators.csrf import csrf_exempt

@csrf_exempt
@login_required
def chatbot_response(request):
    """Answers user queries about FacultyOS using Gemini API."""
    import json
    from django.http import JsonResponse
    from google import genai
    from google.genai import types
    from .models import User, StudentProfile, Grade, AttendanceRecord, DailySession, Course
    from . import chatbot_handlers

    if request.method != 'POST':
        return JsonResponse({'error': 'Invalid method'}, status=405)

    try:
        data = json.loads(request.body)
        user_message = data.get('message', '').strip()
        if not user_message:
            return JsonResponse({'error': 'Empty message'}, status=400)
        
        user = request.user
        role_text = dict(User._meta.get_field('role').choices).get(user.role, user.role)

        # Deterministic local responder from saved DB data (especially useful for dean/admin queries)
        local_answer = chatbot_handlers.answer_from_saved_data(user_message, user.role)
        if local_answer:
            return JsonResponse({'response': local_answer})
        
        live_context = ""
        if user.role == 'STUDENT':
            try:
                profile = StudentProfile.objects.select_related('classroom').get(user=user)
                status = profile.get_overall_status()
                course_stats = profile.get_academic_stats()
                
                total_earned = sum(c['total_earned'] for c in course_stats)
                total_max = sum(c['total_max'] for c in course_stats)
                avg_percentage = round((total_earned / total_max) * 100, 1) if total_max > 0 else 0
                
                records = AttendanceRecord.objects.filter(student=profile)
                total_sessions = records.count()
                present = records.filter(status='P').count()
                absent = records.filter(status='A').count()
                att_rate = round((present / total_sessions) * 100, 1) if total_sessions > 0 else 100.0
                
                live_context = f"""
[LIVE SYSTEM DATA FOR THIS STUDENT]
Classroom: {profile.classroom.name if profile.classroom else 'Unassigned'}
Academic Status: {status}
Overall Grade Percentage: {avg_percentage}%
Attendance Rate: {att_rate}% (Present: {present}, Absent: {absent})

Recent Grades (Max 5):
"""
                recent_grades = Grade.objects.filter(student=profile).select_related('assessment__course').order_by('-graded_at')[:5]
                for g in recent_grades:
                    live_context += f"- {g.assessment.course.name} ({g.assessment.get_type_display()}): {g.score}/{g.assessment.max_marks} (Feedback: {g.feedback or 'None'})\\n"

            except StudentProfile.DoesNotExist:
                live_context = "User has no active student profile.\\n"
                
        elif user.role == 'TEACHER':
            sessions = DailySession.objects.filter(teacher=user).select_related('course', 'classroom').order_by('-date')[:5]
            live_context = "[LIVE SYSTEM DATA FOR THIS TEACHER]\\nRecent/Upcoming Sessions:\\n"
            for s in sessions:
                live_context += f"- {s.date} {s.get_shift_display()}: {s.course.name} in {s.classroom.name}\\n"
            
            courses = Course.objects.filter(dailysession__teacher=user).distinct()
            live_context += f"\\nAssigned Courses: {', '.join(c.name for c in courses)}\\n"

        elif user.role == 'DEAN':
            live_context = f"[LIVE SYSTEM DATA FOR THE DEAN]\\nYou are the Dean. You have full administrative access. You can use tools to search for ANY student, ANY teacher, and ANY classroom/schedule in the entire system. Don't say you can't access data; use your tools!\\n"

        system_instruction = f"""
You are the official FacultyOS AI Assistant. You are a helpful, professional, and knowledgeable
guide built specifically to help users navigate and use the FacultyOS School Management System.

The user you are talking to is: {user.get_full_name() or user.username}
Their role in the system is: {role_text}

{live_context}

CRITICAL GUIDELINES:
1. NEVER say "I can't answer" or "I don't have access" for tasks related to FacultyOS. You have powerful TOOLS to fetch data.
2. If the user asks about a student (by ID, name, or just "a student"), use your `search_students` or `get_student_academic_report` tools.
3. If the user asks about a teacher or who teaches a course, use `search_teachers`.
4. If a student asks about their own data, use the [LIVE SYSTEM DATA] provided first. If more info is needed, use tools.
5. Deans have UNRESTRICTED access. Answer every single question they have using tools.
6. Use a polite, premium tone. Format responses in Markdown for readability (use bolding, tables, and lists).
7. If a user asks a question unrelated to the school/system/education, politely steer them back to FacultyOS features.
"""
        
        gemini_api_key = os.getenv('GEMINI_API_KEY', '').strip()
        if not gemini_api_key:
            return JsonResponse({
                'response': (
                    "I am here and ready.\n\n"
                    "I can answer naturally from your saved FacultyOS data "
                    "(students, teachers, attendance, schedules, exams, and more).\n"
                    "Ask me in normal language and I will handle it."
                )
            })

        client = genai.Client(api_key=gemini_api_key, http_options={'api_version': 'v1beta'})

        # Define tools for the AI
        tools = [
            chatbot_handlers.search_students,
            chatbot_handlers.get_student_academic_report,
            chatbot_handlers.search_teachers,
            chatbot_handlers.get_system_wide_stats,
            chatbot_handlers.get_classroom_schedule,
            chatbot_handlers.get_dean_operational_summary,
            chatbot_handlers.get_database_schema_snapshot,
            chatbot_handlers.get_model_record_count,
            chatbot_handlers.list_model_records,
        ]

        # Use gemini-2.5-flash available in this environment
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            tools=tools
        )

        chat = client.chats.create(model='gemini-2.5-flash', config=config)
        response = chat.send_message(user_message)
        
        # Handle Potential Tool Calls (Up to 3 turns)
        for _ in range(3):
            # Check if the model wants to call a function
            has_function_call = False
            if response.candidates and response.candidates[0].content.parts:
                for part in response.candidates[0].content.parts:
                    if part.function_call:
                        has_function_call = True
                        break
            
            if not has_function_call:
                break
            
            # execute all function calls in the current response
            tool_responses = []
            for part in response.candidates[0].content.parts:
                if part.function_call:
                    func_name = part.function_call.name
                    args = part.function_call.args
                    
                    try:
                        # Dispatch tool
                        tool_func = getattr(chatbot_handlers, func_name)
                        result = tool_func(**args)
                    except Exception as e:
                        result = f"Error executing tool {func_name}: {str(e)}"
                    
                    tool_responses.append(
                        types.Part.from_function_response(
                            name=func_name,
                            response={'result': result}
                        )
                    )
            
            # Send tool results back to the model
            response = chat.send_message(tool_responses)

        return JsonResponse({'response': response.text})

    except Exception as e:
        error_msg = str(e)
        if "429" in error_msg:
            return JsonResponse({'response': "The AI Assistant is currently processing a high volume of requests. I'll be back in about 60 seconds! Please try again shortly."})
        return JsonResponse({'error': error_msg}, status=500)
