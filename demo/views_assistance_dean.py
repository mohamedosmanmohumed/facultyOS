from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from .models import User, SystemConfiguration

def assistance_dean_required(view_func):
    def wrapper(request, *args, **kwargs):
        if request.user.is_authenticated and request.user.role == 'ASSISTANCE_DEAN':
            return view_func(request, *args, **kwargs)
        messages.error(request, "Access denied. Assistance Dean privileges required.")
        return redirect('dashboard')
    return wrapper

@login_required
@assistance_dean_required
def assistance_dean_dashboard(request):
    from .models import SystemConfiguration, Semester
    config = SystemConfiguration.objects.first()
    current_semester = Semester.objects.filter(is_current=True).first()
    
    is_almost_ended = False
    if current_semester and current_semester.start_date and current_semester.duration_months:
        from datetime import date, timedelta
        end_date = current_semester.start_date + timedelta(days=current_semester.duration_months * 30)
        if date.today() >= (end_date - timedelta(days=10)):
            is_almost_ended = True

    stats = {
        'staff_count': User.objects.filter(role__in=['TEACHER']).count(),
        'student_count': 0, # Placeholder
    }
    return render(request, 'demo/assistance_dean_dashboard.html', {
        'stats': stats,
        'is_almost_ended': is_almost_ended,
        'sys_config': config,
        'current_semester': current_semester
    })
