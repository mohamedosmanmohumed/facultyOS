from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from .models import User, SystemConfiguration

@login_required
def profile_view(request):
    if request.method == 'POST':
        user = request.user
        username = request.POST.get('username')
        first_name = request.POST.get('first_name')
        last_name = request.POST.get('last_name')
        email = request.POST.get('email')
        phone = request.POST.get('phone')
        gender = request.POST.get('gender')
        profile_picture = request.FILES.get('profile_picture')
        from django.core.validators import validate_email
        from django.core.exceptions import ValidationError

        # Basic validation
        if not username:
            messages.error(request, "Username is required.")
        else:
            try:
                validate_email(email)
                email_valid = True
            except ValidationError:
                messages.error(request, "Please enter a valid email address.")
                email_valid = False
                
            if email_valid:
                # Check if username is taken by another user
                if User.objects.filter(username=username).exclude(id=user.id).exists():
                    messages.error(request, "This username is already taken.")
                # Check if email is taken by another user
                elif User.objects.filter(email=email).exclude(id=user.id).exists():
                    messages.error(request, "This email address is already registered to another account.")
                else:
                    email_changed = (user.email != email)
                    
                    user.username = username
                    if user.role != 'STUDENT' and (first_name or last_name):
                        user.first_name = first_name or user.first_name
                        user.last_name = last_name or user.last_name
                    user.email = email
                    user.phone = phone
                    user.gender = gender
                    if profile_picture:
                        user.profile_picture = profile_picture
                        
                    if email_changed:
                        user.email_verified = False
                        # Generate 6 digit code
                        import random
                        from datetime import datetime, timedelta
                        from django.utils import timezone
                        from .utils import send_verification_email
                        
                        code = str(random.randint(100000, 999999))
                        user.verification_code = code
                        user.verification_code_expires = timezone.now() + timedelta(minutes=15)
                        user.save()
                        
                        success, result_msg = send_verification_email(user, code)
                        if success:
                            messages.info(request, "Please verify your new email address. We sent a 6-digit code to your inbox.")
                        else:
                            messages.warning(request, f"Error sending email: {result_msg}. Please contact the administrator or try again.")
                        return redirect('verify_email')
                    else:
                        user.save()
                        messages.success(request, "Profile updated successfully.")
                        return redirect('profile')
                
    return render(request, 'demo/profile.html')

@login_required
def verify_email(request):
    if request.user.email_verified:
        return redirect('profile')
        
    if request.method == 'POST':
        code = request.POST.get('code')
        from django.utils import timezone
        
        if not code:
            messages.error(request, "Please enter the verification code.")
        elif getattr(request.user, 'verification_code_expires', None) and timezone.now() > request.user.verification_code_expires:
            messages.error(request, "Verification code has expired. Please update your profile again to send a new code.")
        elif code == request.user.verification_code:
            request.user.email_verified = True
            request.user.verification_code = None
            request.user.verification_code_expires = None
            request.user.save()
            messages.success(request, "Email verified successfully!")
            return redirect('dashboard')
        else:
            messages.error(request, "Invalid verification code.")
            
    return render(request, 'demo/verify_email.html')

@login_required
def resend_verification_code(request):
    user = request.user
    if user.email_verified:
        return redirect('profile')

    import random
    from datetime import timedelta
    from django.utils import timezone
    from .utils import send_verification_email

    code = str(random.randint(100000, 999999))
    user.verification_code = code
    user.verification_code_expires = timezone.now() + timedelta(minutes=15)
    user.save()

    success, result_msg = send_verification_email(user, code)
    if success:
        messages.success(request, "A new verification code has been sent to your email.")
    else:
        messages.error(request, f"Failed to send email: {result_msg}")

    return redirect('verify_email')

from django.views.decorators.http import require_POST
from .models import Notification

@login_required
@require_POST
def mark_notifications_read(request):
    from django.http import JsonResponse
    Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
    return JsonResponse({'status': 'ok'})

@login_required
def view_notification(request, notification_id):
    from django.shortcuts import get_object_or_404
    notification = get_object_or_404(Notification, id=notification_id, user=request.user)
    if not notification.is_read:
        notification.is_read = True
        notification.save()
    return render(request, 'demo/notification_detail.html', {'notification': notification})

@login_required
def student_id_card_view(request):
    """Renders the digital Student ID card for printing or viewing."""
    if request.user.role != 'STUDENT':
        messages.error(request, "Access restricted to students only.")
        return redirect('dashboard')
    
    if not request.user.is_profile_complete:
        messages.warning(request, "Complete your profile (photo, phone, gender, and verified email) to generate your ID card.")
        return redirect('profile')
        
    config = SystemConfiguration.objects.first()
    student = getattr(request.user, 'student_profile', None)
    
    if not student:
        messages.error(request, "Student profile not found.")
        return redirect('profile')

    return render(request, 'demo/student_id_card.html', {
        'student': student,
        'config': config,
        'user': request.user
    })
