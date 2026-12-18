# c:\Users\Mubar\Desktop\FacultyOs\demo\utils.py

from django.core.mail import get_connection, EmailMultiAlternatives
from django.utils.html import strip_tags
from .models import SystemConfiguration
from email.mime.image import MIMEImage
import os

def get_email_branding():
    config = SystemConfiguration.objects.first()
    if not config:
        return "FacultyOS", "University", None
    return config.faculty_name, config.university_name, config.logo

def send_verification_email(user, code):
    config = SystemConfiguration.objects.first()
    if not config or not config.smtp_email or not config.smtp_password:
        return False, "SMTP configuration not found."

    faculty_name, uni_name, logo = get_email_branding()
    
    logo_cid = "university_logo"
    logo_html = ""
    if logo:
        # Increased size to 120px for better visibility
        logo_html = f'<img src="cid:{logo_cid}" alt="{uni_name}" style="height: 120px; width: auto; margin: 0 auto;">'
    else:
        logo_html = f'<h1 style="color: #4f46e5; margin: 0; font-size: 28px;">{uni_name}</h1>'

    try:
        connection = get_connection(
            backend='django.core.mail.backends.smtp.EmailBackend',
            host='smtp.gmail.com',
            port=587,
            username=config.smtp_email,
            password=config.smtp_password,
            use_tls=True,
            fail_silently=False,
        )

        subject = f'Verification Code: {code} - {faculty_name}'
        html_message = f"""
        <div style="font-family: 'Segoe UI', Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 40px 20px; background-color: #f1f5f9;">
            <div style="background-color: #ffffff; border-radius: 24px; overflow: hidden; box-shadow: 0 20px 25px -5px rgba(0, 0, 0, 0.1);">
                <div style="background-color: #4f46e5; padding: 40px 20px; text-align: center;">
                    <div style="background-color: #ffffff; display: inline-block; padding: 10px; border-radius: 20px; margin-bottom: 20px;">
                        {logo_html}
                    </div>
                    <h2 style="color: #ffffff; margin: 0; font-size: 24px; font-weight: 800; letter-spacing: -0.025em;">{faculty_name}</h2>
                </div>
                <div style="padding: 40px; text-align: center;">
                    <h3 style="color: #1e293b; font-size: 20px; margin-bottom: 10px;">Verify Your Identity</h3>
                    <p style="color: #64748b; font-size: 16px; line-height: 1.6; margin-bottom: 30px;">Hello <strong>{user.get_full_name() or user.username}</strong>,<br>Use the secure code below to complete your registration/update in <strong>{faculty_name}</strong>.</p>
                    <div style="background-color: #f8fafc; border: 2px dashed #e2e8f0; border-radius: 16px; padding: 25px; margin-bottom: 30px;">
                        <span style="font-family: inherit; font-size: 36px; font-weight: 900; letter-spacing: 8px; color: #4f46e5;">{code}</span>
                    </div>
                    <p style="color: #94a3b8; font-size: 13px;">This code expires in 15 minutes. This is an automated security mail from {uni_name}.</p>
                </div>
                <div style="background-color: #f8fafc; padding: 20px; text-align: center; border-top: 1px solid #f1f5f9;">
                    <p style="color: #64748b; font-size: 12px; margin: 0;">&copy; 2026 {uni_name}. Powered by FacultyOS.</p>
                </div>
            </div>
        </div>
        """
        msg = EmailMultiAlternatives(
            subject=subject, body=strip_tags(html_message),
            from_email=f"{faculty_name} <{config.smtp_email}>", to=[user.email], connection=connection
        )
        msg.attach_alternative(html_message, "text/html")
        
        # Attach logo as CID
        if logo and os.path.exists(logo.path):
            with open(logo.path, 'rb') as f:
                img = MIMEImage(f.read())
                img.add_header('Content-ID', f'<{logo_cid}>')
                img.add_header('Content-Disposition', 'inline', filename=os.path.basename(logo.path))
                msg.attach(img)
        
        msg.send()
        return True, "Code sent."
    except Exception as e:
        return False, str(e)

def send_announcement_email(user_list, subject, title, body, cta_url=None):
    config = SystemConfiguration.objects.first()
    if not config or not config.smtp_email or not config.smtp_password:
        return False, "SMTP missing."

    recipient_list = [u.email for u in user_list if u.email]
    if not recipient_list:
        return False, "No recipients."

    faculty_name, uni_name, logo = get_email_branding()
    logo_cid = "announcement_logo"
    # Increased size for clarity
    logo_html = f'<img src="cid:{logo_cid}" style="height: 100px; width: auto;">' if logo else f'<span style="font-weight: 900;">{uni_name}</span>'

    cta_button_html = ""
    if cta_url:
        cta_button_html = f'<a href="{cta_url}" style="background-color: #4f46e5; color: #ffffff; padding: 14px 28px; border-radius: 12px; text-decoration: none; font-weight: bold; font-size: 16px; display: inline-block;">View in Student Portal</a>'

    try:
        connection = get_connection(
            backend='django.core.mail.backends.smtp.EmailBackend', host='smtp.gmail.com', port=587,
            username=config.smtp_email, password=config.smtp_password, use_tls=True
        )

        html_message = f"""
        <div style="font-family: 'Segoe UI', Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 40px 20px; background-color: #f1f5f9;">
            <div style="background-color: #ffffff; border-radius: 24px; overflow: hidden; box-shadow: 0 20px 25px -5px rgba(0, 0, 0, 0.1);">
                <div style="background-color: #4f46e5; padding: 40px 20px; text-align: center;">
                    <div style="background-color: #ffffff; display: inline-block; padding: 10px; border-radius: 20px; margin-bottom: 20px;">
                        {logo_html}
                    </div>
                    <h2 style="color: #ffffff; margin: 0; font-size: 24px; font-weight: 800; letter-spacing: -0.025em;">{faculty_name}</h2>
                </div>
                <div style="padding: 40px; text-align: center;">
                    <h3 style="color: #1e293b; font-size: 20px; margin-bottom: 10px;">{title}</h3>
                    <div style="background-color: #f8fafc; border: 1px solid #e2e8f0; border-radius: 16px; padding: 25px; margin-bottom: 30px; text-align: left;">
                        <p style="margin: 0; color: #475569; font-size: 16px; line-height: 1.7; white-space: pre-wrap;">{body}</p>
                    </div>
                    {cta_button_html}
                </div>
                <div style="background-color: #f8fafc; padding: 20px; text-align: center; border-top: 1px solid #f1f5f9;">
                    <p style="color: #64748b; font-size: 12px; margin: 0;">&copy; 2026 {uni_name}. Official academic notification.</p>
                </div>
            </div>
        </div>
        """
        msg = EmailMultiAlternatives(
            subject=subject, body=strip_tags(html_message),
            from_email=f"{faculty_name} <{config.smtp_email}>", bcc=recipient_list, connection=connection
        )
        msg.attach_alternative(html_message, "text/html")

        if logo and os.path.exists(logo.path):
            with open(logo.path, 'rb') as f:
                img = MIMEImage(f.read())
                img.add_header('Content-ID', f'<{logo_cid}>')
                img.add_header('Content-Disposition', 'inline', filename=os.path.basename(logo.path))
                msg.attach(img)

        msg.send()
        return True, "Emailed."
    except Exception as e:
        return False, str(e)

def send_password_reset_email(user, new_password):
    config = SystemConfiguration.objects.first()
    if not config or not config.smtp_email or not config.smtp_password:
        return False, "SMTP configuration not found."

    faculty_name, uni_name, logo = get_email_branding()
    logo_cid = "reset_logo"
    logo_html = f'<img src="cid:{logo_cid}" alt="{uni_name}" style="height: 100px; width: auto; margin: 0 auto;">' if logo else f'<h1 style="color: #4f46e5; margin: 0;">{uni_name}</h1>'

    try:
        connection = get_connection(
            backend='django.core.mail.backends.smtp.EmailBackend',
            host='smtp.gmail.com',
            port=587,
            username=config.smtp_email,
            password=config.smtp_password,
            use_tls=True,
            fail_silently=False,
        )

        subject = f'Password Reset - {faculty_name}'
        html_message = f"""
        <div style="font-family: 'Segoe UI', Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 40px 20px; background-color: #f1f5f9;">
            <div style="background-color: #ffffff; border-radius: 24px; overflow: hidden; box-shadow: 0 20px 25px -5px rgba(0, 0, 0, 0.1);">
                <div style="background-color: #4f46e5; padding: 40px 20px; text-align: center;">
                    <div style="background-color: #ffffff; display: inline-block; padding: 10px; border-radius: 20px; margin-bottom: 20px;">
                        {logo_html}
                    </div>
                </div>
                <div style="padding: 40px; text-align: center;">
                    <h3 style="color: #1e293b; font-size: 20px; margin-bottom: 10px;">Password Reset Successful</h3>
                    <p style="color: #64748b; font-size: 16px; line-height: 1.6; margin-bottom: 30px;">
                        Hello <strong>{user.get_full_name() or user.username}</strong>,<br>
                        Your password for <strong>{faculty_name}</strong> has been reset.
                    </p>
                    <div style="background-color: #f8fafc; border: 1px solid #e2e8f0; border-radius: 16px; padding: 25px; margin-bottom: 30px; text-align: left;">
                        <p style="margin: 0 0 10px 0; color: #64748b; font-size: 14px;">Your New Credentials:</p>
                        <p style="margin: 0; color: #1e293b; font-size: 16px;"><strong>Username:</strong> {user.username}</p>
                        <p style="margin: 5px 0 0 0; color: #1e293b; font-size: 16px;"><strong>Password:</strong> {new_password}</p>
                    </div>
                    <p style="color: #f43f5e; font-size: 14px; font-weight: 600; margin-bottom: 30px;">
                        ⚠️ You will be required to change this password upon your next login.
                    </p>
                    <a href="#" style="background-color: #4f46e5; color: #ffffff; padding: 14px 28px; border-radius: 12px; text-decoration: none; font-weight: bold; font-size: 16px; display: inline-block;">Login to Portal</a>
                </div>
                <div style="background-color: #f8fafc; padding: 20px; text-align: center; border-top: 1px solid #f1f5f9;">
                    <p style="color: #64748b; font-size: 12px; margin: 0;">&copy; 2026 {uni_name}. All rights reserved.</p>
                </div>
            </div>
        </div>
        """
        msg = EmailMultiAlternatives(
            subject=subject, body=strip_tags(html_message),
            from_email=f"{faculty_name} <{config.smtp_email}>", to=[user.email], connection=connection
        )
        msg.attach_alternative(html_message, "text/html")
        
        if logo and os.path.exists(logo.path):
            with open(logo.path, 'rb') as f:
                img = MIMEImage(f.read())
                img.add_header('Content-ID', f'<{logo_cid}>')
                img.add_header('Content-Disposition', 'inline', filename=os.path.basename(logo.path))
                msg.attach(img)
        
        msg.send()
        return True, "Email sent."
    except Exception as e:
        return False, str(e)
