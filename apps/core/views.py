from django.shortcuts import redirect


def home(request):
    return redirect("finance:dashboard" if request.user.is_authenticated else "account_login")
