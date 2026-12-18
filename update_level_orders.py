from demo.models import Level

def update_orders():
    levels = {
        'Freshman': 1,
        'Sophomore': 2,
        'Junior': 3,
        'Senior': 4
    }
    for name, order in levels.items():
        lvl = Level.objects.filter(name__icontains=name).first()
        if lvl:
            lvl.order = order
            lvl.save()
            print(f"Updated {name} to order {order}")
        else:
            print(f"Could not find level {name}")

if __name__ == "__main__":
    import django
    import os
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'Faculty.settings')
    django.setup()
    update_orders()
